"""Passes a complaint on to the complaints agent: an email by itself, and a call, a note or a letter after one click.

The complaints agent counts from the date in the file, and knows an email only by the name of its file. So the CRM writes the day on which
the client complained, and passes each complaint on only once.

It goes into the practice mailbox of that agent as an ordinary email file. This is the only thing that the CRM ever adds to another tool.
That agent decides again if it is a complaint.
"""
import email
import hashlib
import json
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

from app import saves
from app.gate import PAPERS_AND_NOTES
from app.model import settings
from app.pages import day
from app.rules import TODAY, stamp
from app.saving import UNDONE, AlreadyDone
from app.second import as_date
from app.texts import say

HERE = Path(__file__).resolve().parent.parent
US, OUR_ADDRESS, TO = "Fernhaven Wealth CRM", "crm@fernhaven.example", "service@fernhaven.example"
SIGN = "Complaint"


class NotReached(Exception):
    """The mailbox of the complaints agent is not there, or cannot be written to."""


class NoSuchDay(Exception):
    """The day on which the client complained is missing, or lies after the day of the note."""


def inbox():
    """With "mailbox": "off" in settings.json the CRM reads the complaints agent and puts nothing there. Then the folder counts as not reached, and an email goes on later."""
    said = settings()["other_tools"]["complaints"]
    return HERE / said["data"] / "mailbox" / ("inbox" if said.get("mailbox") != "off" else "switched off in settings.json")


def unhappy(item):
    """A note, an email or a letter that sounds like a complaint, and was not passed on yet. While a person still has to say if it is one, it does not count."""
    note = (item["reading"] or {}).get("note") or {}
    return bool(note.get("complaint")) and not asks(item) and not note.get("passed") and item["state"] != UNDONE


def asks(item):
    """Does it wait for the answer to "Is this a complaint?" """
    note = (item["reading"] or {}).get("note") or {}
    return bool(note.get("complaint_doubt")) and not note.get("complaint_answer")


class Passing:
    def __init__(self, saving, inbox=inbox):
        self.saving, self.database, self.intake, self.inbox = saving, saving.database, saving.intake, inbox

    def by_itself(self, number):
        """An email goes on at once, and so does a complaint from the client portal. For an email: while automatic saving is on, also when its entry still waits for a person. When the mailbox cannot be reached, again() tries it later."""
        item = self.intake.get(number)
        if not unhappy(item):
            return
        note = item["reading"]["note"]
        sorted_there = note.get("portal") == SIGN  # the client portal says so, and not our AI
        if not sorted_there and (note["how"] != "Email" or note.get("complaint_answer") != "Yes" and not self.saving.gate.may_work_alone(PAPERS_AND_NOTES)):
            return
        try:
            self._pass(item, None, None)
        except NotReached:
            with self.database.change() as db:
                self._note_down(db, item, try_again=True)

    def after_answer(self, number, account, seconds):
        """A person has just said that an email is a complaint. It goes on at once, and for a call or a note there is the click, as always."""
        item = self.intake.get(number)
        if not unhappy(item) or item["reading"]["note"].get("complaint_answer") != "Yes" or not (self.is_email(item) or item["reading"]["note"].get("portal")):
            return
        try:
            self._pass(item, account, seconds)
        except NotReached:
            with self.database.change() as db:
                self._note_down(db, item, try_again=True)

    def again(self):
        """The emails for which the mailbox was not there."""
        for item in self.intake.all():
            if ((item["reading"] or {}).get("note") or {}).get("try_again"):
                self.by_itself(item["id"])

    def by_person(self, item, account, seconds, day=""):
        """day: on which the client complained, for anything but an email."""
        if not unhappy(item):
            raise AlreadyDone
        if day and self.day_of(item):
            day = as_date(day)
            if not day or day > min(self.day_of(item), TODAY.isoformat()):
                raise NoSuchDay
        self._pass(item, account, seconds, day)

    def day_of(self, item):
        """The day of a call, a note or a letter. Nothing for an email, which brings its own date."""
        if self.is_email(item):
            return None
        return next((row["date"] for row in self.database.rows("contacts") if row["_item"] == item["id"]), item["added_at"][:10])

    def is_email(self, item):
        return bool(item["file"]) and item["reading"]["note"]["how"] == "Email"

    def _mark(self, item):
        """The same for the same complaint, also when somebody saved the email again or undid its entry: the email's own number, or its words."""
        if not self.is_email(item):
            return item["print"]
        data = saves.read(self.intake.folder / item["file"])
        own = email.message_from_bytes(data, policy=policy.default).get("Message-ID")
        return hashlib.sha256(str(own).strip().encode() if own else b" ".join(data.split())).hexdigest()

    def _pass(self, item, account, seconds, day_given=None):
        """The file has the same name each time, and a complaint that was passed on before only gets the mark here."""
        now, mark, new_day = stamp(self.saving.clock()), self._mark(item), None
        if not any(((one["reading"] or {}).get("note") or {}).get("mark") == mark for one in self.intake.all()):
            new_day = day_given or self.day_of(item)
            self._put_in(f"crm-{item['id']}-{mark[:12]}", self._as_email(item, new_day, mark))
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            if not self._note_down(db, item, passed=now, mark=mark, **({"day": new_day} if new_day else {})):
                raise AlreadyDone
            if new_day:
                db.execute("UPDATE contacts SET date = ? WHERE _item = ?", (new_day, item["id"]))
            words = say("passed_on", date=day(now[:10]))
            db.execute("UPDATE contacts SET what_was_said = what_was_said || ? WHERE _item = ?", (f" {words}", item["id"]))
            if account:
                self.saving.add_suggestions(db, item["client_id"], f"{item['reading']['type']}, {item['name']}", [(SIGN, say("may_be_a_complaint"), "", "Taken", None)], account, seconds, item["id"], job=PAPERS_AND_NOTES)
                self.saving.log.add(account, "Passed on a complaint", item["client_id"], item["name"], now, db)
            elif item["save_id"]:
                db.execute("UPDATE ai_saves SET what_was_done = what_was_done || ? WHERE save_id = ?", (f". {say('passed_it_on')}", item["save_id"]))
            else:
                self.saving.did_alone(db, None, say("passed_it_on"), item, say("checks_to_pass_on"))

    def _note_down(self, db, item, **facts):
        """Keeps it with the note. False when somebody was first."""
        reading = json.loads(db.execute("SELECT reading FROM added WHERE id = ?", (item["id"],)).fetchone()[0])
        if reading["note"].get("passed"):
            return False
        reading["note"] = {key: value for key, value in reading["note"].items() if key != "try_again"} | facts
        db.execute("UPDATE added SET reading = ? WHERE id = ?", (json.dumps(reading, ensure_ascii=False), item["id"]))
        return True

    def _as_email(self, item, day_given, mark):
        """An email goes on as it came. For anything else the CRM writes one, in its own name and with the client number, and says that the client did not write it."""
        note = item["reading"]["note"]
        if self.is_email(item):
            return saves.read(self.intake.folder / item["file"])
        client = item["client_id"] or (item["reading"].get("client") or {}).get("client")
        message = EmailMessage(policy=policy.SMTP)
        message["From"], message["To"], message["Subject"] = f"{US} <{OUR_ADDRESS}>", TO, say("passed_on_subject", how=note["how"].lower() or "contact")
        message["Date"] = format_datetime(datetime.fromisoformat(day_given).replace(tzinfo=timezone.utc))
        message["Message-ID"] = f"<crm-{item['id']}-{mark[:12]}@fernhaven.example>"
        message.set_content(say("passed_on_text", who=note.get("writer") or self.saving.person_of(item["who"]), how=note["how"].lower() or "contact", client=client or say("client_not_known"), words=note.get("text") or note["what_was_said"]), cte="8bit")
        return bytes(message)

    def _put_in(self, name, data):
        """Under another name first, so that a half-written email is never read."""
        try:
            place = self.inbox()
            if not place.is_dir():
                raise NotReached
            saves.write(place / f"{name}.eml", data)
        except OSError as error:
            raise NotReached from error
