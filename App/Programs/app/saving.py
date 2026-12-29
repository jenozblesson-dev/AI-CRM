"""What the AI saves alone, and what waits for a person. Fixed rules decide this, and not the AI model.

A paper is saved alone only when all save checks are true. Otherwise nothing is saved, and it waits in "Please check" with the
failed check in plain words. Everything that belongs to one paper is saved together, or nothing is, and never twice.
"""
import json
import re
import time
from copy import deepcopy
from dataclasses import dataclass
from datetime import date

from app import days, files, finding, papers, possible, saves, support, suspicion
from app.changes import KINDS
from app.gate import PAPERS_AND_NOTES, PREPARED_CHANGES
from app.contacts import TEAM_LEADER, AlreadyDone, Contacts, is_reply
from app.intake import CHECK, INCOMING
from app.log import THE_AI
from app.model import settings
from app.notes import blank
from app.pages import day
from app.pairs import DIFFERENT, Pairs, alike
from app.reading import joint_name
from app.rules import TODAY, VERSION, source, stamp, value as rule
from app.second import EMAIL, POSTCODE, as_date, pieces
from app.texts import every_version, say

SAVED, NOT_USED, CONFIRMED = "Saved by the AI", "Not used", "Confirmed by a person"
PICTURES_ALONE = False  # in version 1 a person confirms every scan and photo, because the pass mark for saving them alone was not reached (section 11, "After round 3")
LONGEST_OWN_WORDS = 2000  # characters of an email in a contact, as many as a typed note can have
WITH_LEADER, UNDONE = "Waits for the team leader", "Undone"
FORM, NEW_BUSINESS = "Application form", "New Business"
NOTE, LETTER = "Note", "Letter"
WITH_PERSON = {"Something else"}
CHANGES = {"new_address": "address", "new_phone": "phone", "new_email": "email"}  # only a person changes these
PERMISSIONS = {"Permission form": "Signed permission form", "Power of attorney": "Power of attorney"}  # {type of paper: kind of permission}. Only Client Care confirms these
PREPARED = {"New address", "New phone number", "New email address", papers.MAY_SPEAK.name}  # a person always decides about these details
CHANGE_PAPER = "Change of details"
FOLLOW_THE_NAME = ("client_name", "main_contact")
WRONG = ("Wrong client", "Should have gone to a person", "Money or bank account wrong", "Told something to the wrong person", "Wrong detail", "Something missing", "Wrong words", "Too late", "Other")
ANOTHER_REASON = "Another reason"
WHY_UNDO = (*(f"The AI was wrong: {kind}" for kind in WRONG), ANOTHER_REASON)
ID_PAPERS = {"Passport", "Driving licence"}
FIRST_NEW_CLIENT = 3001
CHECK_NEEDED, FOUND_BY_RULE = "Second check needed", {"Same person?", "Client ID"}
PHONE = re.compile(r"\+?[\d ()-]{10,20}")


class ForClientCare(Exception):
    """The paper turned out to be a permission to speak, so it now waits for Client Care."""


@dataclass
class Failed:
    number: int  # of the save check. 0 when automatic saving is switched off, or when this kind of paper always goes to a person
    words: str
    twins: tuple = ()  # the clients that may be the same person


class CannotUndo(Exception):
    """The text says why."""


class WhyNeeded(Exception):
    """Undo asks why."""


class KindNeeded(Exception):
    """A second check with "Wrong" needs one of the 9 kinds."""


class Values:
    """The details of a reading by name. counted leaves out what the two readings do not agree on."""
    def __init__(self, reading, counted=False):
        self.all = [one for one in reading["values"] if one["value"] not in (None, "") and (one["second"] is None or not counted)]

    def get(self, key, person=None):
        return next((one["value"] for one in self.all if one["key"] == key and one["person"] == person), None)

    def persons(self):
        return list(dict.fromkeys(one["person"] for one in self.all if one["person"]))

    def of(self, person):
        return {one["key"]: one["value"] for one in self.all if one["person"] == person}


def _undecided(one):
    """The two readings of this detail differ, and a person has not chosen yet."""
    return one["second"] is not None and one["value"] not in (None, "")


def needed(reading):
    """The details without which nothing is saved alone: [(person or nothing, key, plain name)]."""
    if reading["type"] == NOTE or reading.get("typed"):  # an order that a person typed has only what they typed
        return []
    if reading["type"] != FORM:
        name = next((key for key in ("company", "trust", "full_name") if key in papers.TYPES[reading["type"]][1]), None)
        listed = [(None, name, papers.TYPES[reading["type"]][1][name].name), (None, "issue_date", "Issue date")] if name else []
        listed += [(None, "may_speak", papers.MAY_SPEAK.name)] if reading["type"] in PERMISSIONS else []
        return listed + ([(None, "expiry_date", "Expiry date")] if reading["type"] in ID_PAPERS else [])
    values = Values(reading)
    kind, persons = values.get("client_type"), values.persons()
    listed = [(None, "client_type", "Client type"), (None, "client_name", "Client name"), (None, "product", "Product")]
    who = persons if kind == "Joint clients" else persons[:1]  # for a company or trust, the first linked person
    if not who or kind == "Joint clients" and len(who) < 2:
        listed.append((None, "person", "A person"))
    return listed + [(person, key, name) for person in who for key, name in (("full_name", "Full name"), ("date_of_birth", "Date of birth"), ("address", "Address"))]


class Saving:
    def __init__(self, database, fields, intake, gate, changes):
        self.database, self.fields, self.intake, self.gate, self.changes, self.log, self.clock = database, fields, intake, gate, changes, changes.log, time.time
        self.contacts = Contacts(database, changes.log)
        self.pairs = Pairs(database, changes.log)
        self.person_of = lambda name: name  # {sign-in name: the person}, set when the app starts
        self.sent_by = lambda number: None  # the client who sent this paper on the portal, set by portal.py
        self.applied = lambda number: None  # (number of an application on the portal, does this paper still wait for its form), set by portal.py
        self.team_leader = TEAM_LEADER  # the person, set when the app starts. Gets the tasks from a file that nobody added by hand
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS not_confirmed (client_id TEXT, part TEXT, record TEXT, key TEXT, name TEXT, person TEXT, value TEXT, place TEXT)")
            # The last number that a line of the AI got. Without this, the next line would take the number of a deleted one, and hide the gap
            db.execute("CREATE TABLE IF NOT EXISTS last_line (id INTEGER PRIMARY KEY CHECK (id = 1), number INTEGER)")
            db.execute("INSERT OR IGNORE INTO last_line VALUES (1, ?)", (max(self._line_numbers(db), default=0),))

    # The save checks

    def failed_checks(self, reading, by_person=False, decided_different=False):
        """The save checks that are not true. For a person who confirms, only what nobody may skip is checked again."""
        values = Values(reading, counted=not by_person)
        failed = [] if by_person or self.gate.may_work_alone(PAPERS_AND_NOTES) else [Failed(0, say("saving_is_off"))]
        if not (by_person and decided_different):
            failed += self._check_1(reading, values, by_person)
        failed += self._check_2(reading, values, by_person) + self._check_3(reading, values) + self._check_note(reading)
        if by_person:
            return failed
        if (sender := reading.get("sent_by")) and (reading["type"] == FORM or self.found(reading, values).client != sender):
            failed.append(Failed(1, say("portal_paper_of_other", client=sender)))
        if reading.get("applied") is not None and not reading.get("sent_by"):
            failed.append(Failed(0, say("portal_application", number=reading["applied"])))
        if reading["is_picture"] and not PICTURES_ALONE:
            failed.append(Failed(0, say("picture_always_a_person")))
        if made_from_words(reading):
            failed.append(Failed(0, say("confirm_the_entry")))
        changed = [KINDS[key] for new, key in CHANGES.items() if values.get(new)] if reading["type"] == CHANGE_PAPER else []
        if reading["type"] == CHANGE_PAPER:
            failed.append(Failed(4, say("would_change", names=", ".join(changed) or "contact details")))
        if reading["order"]:
            failed.append(Failed(5, say("order_to_the_ai", line=reading["order"])))
        if reading["bank_details"]:
            failed.append(Failed(5, say("bank_details")))
        if reading.get("same_file"):
            failed.append(Failed(6, say("same_file", paper=reading["same_file"])))
        if reading["type"] in WITH_PERSON:
            failed.append(Failed(0, say("always_a_person", kind=reading["type"])))
        if reading["type"] in PERMISSIONS:
            due = days.due(rule("days_check_power_of_attorney"))
            failed.append(Failed(0, say("client_care_checks", kind=reading["type"], date=day(due), source=source("days_check_power_of_attorney")) if due else f"{say('client_care_decides', kind=reading['type'])} {days.not_known()}"))
        return failed

    def _check_1(self, reading, values, by_person):
        """Exactly one client fits, or for a new client none has the same date of birth and a similar name."""
        if reading["type"] == FORM:
            twins = self.twins([(values.get("full_name", person), values.get("date_of_birth", person)) for person in values.persons()])
            return [Failed(1, _maybe_the_same(twins), tuple(twins))] if twins else []
        if by_person:
            return [] if self.is_client((reading["client"] or {}).get("client")) else [Failed(1, say("choose_client"))]
        if reading["type"] == NOTE or reading.get("typed"):
            client = reading["client"]
            return [] if client["client"] else [Failed(1, say("which_client_fits", names=self._names(client["several"])) if client["several"] else say("no_client_in_note"))]
        found = self.found(reading, values)
        if not found.client:
            return [Failed(1, say("no_client_fits"))]
        return [] if found.agreed else [Failed(1, say("only_the_name", client=found.client))]

    def _names(self, clients):
        names = {row["client_id"]: row["client_name"] for row in self.database.rows("clients")}
        return " or ".join(f"{names.get(client, 'an unknown client')} ({client})" for client in dict.fromkeys(clients))

    def _check_note(self, reading):
        """The entry holds only what the note or email says, and each task has a date."""
        note = reading.get("note")
        if not note:
            return []
        if note["problem"]:
            return [Failed(2, say("entry_not_sure"))]
        names = self.fields.parts["contacts"].fields
        if note.get("only_tasks"):
            failed = [] if note["tasks"] else [Failed(2, say("missing", detail=self.fields.parts["tasks"].name))]
        else:
            failed = [Failed(2, say("missing", detail=names[key].name)) for key in ("how", "direction", "reason", "what_was_said") if not note[key]]
        if note.get("complaint_doubt") and not note.get("complaint_answer"):  # the sign stays until a person has answered
            failed.append(Failed(2, say("is_this_a_complaint", words=note["complaint_doubt"])))
        return failed + [Failed(2, one.get("no_date") or say("no_date_for_task", task=one["what"])) for one in note["tasks"] if not as_date(one["due"])]

    def _is_possible(self, client):
        return any(possible.mark(row) for row in self.database.rows("clients") if row["client_id"] == client)

    def is_client(self, client):
        with self.database.change() as db:
            return bool(client and db.execute("SELECT 1 FROM clients WHERE client_id = ? AND _hidden IS NULL", (client,)).fetchone())

    def found(self, reading, values):
        """The client again, but only with the details that both readings agree on, and the address that an email came from."""
        return finding.find(values.of(None), [values.of(person) for person in values.persons()], " ".join([*(str(one["value"]) for one in values.all), reading.get("sender") or ""]), self.database)

    def twins(self, people):
        """[(client ID, name)] of clients with a linked person who has the same date of birth and a similar name."""
        found = {}
        for name, born in people:
            for row in self.database.rows("people"):
                if name and born and row["date_of_birth"] == born and alike(name, row["full_name"]):
                    found[row["client_id"]] = row["full_name"]
        return sorted(found.items())

    def _check_2(self, reading, values, by_person):
        """Every needed detail was read, the second reading agrees, and so does the fixed rule on the type."""
        if by_person and reading["type"] == "Something else":
            return [Failed(2, say("choose_type"))]
        failed, empty = [], _empty(reading)
        differ = {(one["person"], one["key"]) for one in reading["values"] if _undecided(one) and one["second"]}
        for person, key, name in needed(reading):
            if values.get(key, person):
                continue
            whose = f"{name} of {person}" if person else name
            failed.append(Failed(2, say("choose_reading" if (person, key) in differ else "missing" if reading.get("typed_in") else "missing_on_paper" if (person, key) in empty else "could_not_read", detail=whose)))
        if by_person:
            failed += [Failed(2, say("choose_reading", detail=f"{one['name']} of {one['person']}" if one["person"] else one["name"])) for one in reading["values"] if _undecided(one)]
        if not by_person:  # words stand there, and the AI model read nothing. Nobody would look again
            known = {(person, key) for person, key, _ in needed(reading) if not values.get(key, person)}
            failed += [Failed(2, say("could_not_read", detail=f"{name} of {person}" if person else name)) for person, key, name in reading.get("left_out") or () if (person, key) not in known]
        if not by_person and reading.get("by_hand"):
            failed.append(Failed(2, say("written_by_hand")))
        if not by_person:
            failed += [Failed(2, say(one["doubt"], detail=f"{one['name']} of {one['person']}" if one["person"] else one["name"], value=one["value"])) for one in reading["values"] if one.get("doubt")]
        if not by_person and reading.get("only_the_rule"):
            failed.append(Failed(2, say("type_only_by_rule", kind=reading["type"])))
        elif not by_person and reading["type"] != reading["type_by_rule"]:
            failed.append(Failed(2, say("type_is_other", kind=reading["type_by_rule"]) if reading["type_by_rule"] else say("type_not_shown")))
        return failed

    def _check_3(self, reading, values):
        """Every value makes sense."""
        failed, today = [], TODAY.isoformat()
        for one in values.all:
            text, whose = str(one["value"]), f"{one['name']} of {one['person']}" if one["person"] else one["name"]
            if one["key"] in ("date_of_birth", "issue_date", "expiry_date", "director_since"):
                if as_date(text) != text:
                    failed.append(Failed(3, say("no_real_date", detail=whose, value=text)))
                elif one["key"] != "expiry_date" and text > today:
                    failed.append(Failed(3, say("in_the_future", detail=whose, value=day(text))))
            elif one["key"] in ("address", "new_address") and not POSTCODE.search(text):
                failed.append(Failed(3, say("no_postcode", detail=whose, value=text)))
            elif one["key"] in ("phone", "new_phone") and not PHONE.fullmatch(text):
                failed.append(Failed(3, say("no_phone_number", detail=whose, value=text)))
            elif one["key"] in ("email", "new_email") and not EMAIL.fullmatch(text):
                failed.append(Failed(3, say("no_email_address", detail=whose, value=text)))
            elif one["key"] in ("amount", "share_owned") and not re.fullmatch(r"[\d,]+(\.\d+)?", text):
                failed.append(Failed(3, say("no_number", detail=whose, value=text)))
        issued, expires = values.get("issue_date"), values.get("expiry_date")
        if issued and expires and issued >= expires:
            failed.append(Failed(3, say("expires_too_early")))
        kind, product = values.get("client_type"), values.get("product")
        if kind and product and product not in rule("products_by_client_type").get(kind, ()):
            who = {"Joint clients": "Joint clients", "Company": "A company", "Trust": "A trust"}.get(kind, kind)
            failed.append(Failed(3, say("cannot_hold", who=who, product=product, source=source("products_by_client_type"))))
        return failed

    # After a paper was read

    def after_reading(self, number):
        """Saves alone, or puts the paper in "Please check"."""
        item = self.intake.get(number)
        reading = item["reading"]
        self._add_empty_boxes(reading)
        reading["same_file"] = self._same_file(item)
        if applied := self.applied(number):
            reading["applied"], waits = applied
            if waits:  # it is nobody's paper until a person confirmed the form
                self.intake.update(number, reading=json.dumps(reading, ensure_ascii=False))
                return
        if sender := self.sent_by(number):
            reading["sent_by"] = sender
            if not (reading["client"] or {}).get("client"):
                reading["client"] = {"client": sender, "person": None, "several": []}
        failed = self.failed_checks(reading)
        if failed:
            self._keep_own_words(item, reading)
            if self._is_for_the_section(item, reading):
                self._leave_to_the_section(item, reading)
                return
            self.intake.update(number, state=CHECK, reading=json.dumps(reading, ensure_ascii=False), failed=json.dumps([one.words for one in failed], ensure_ascii=False))
            self._ask_before_saving(item, reading)
            return
        if reading["type"] not in (FORM, NOTE):
            found = self.found(reading, Values(reading, counted=True))
            reading["client"] |= {"client": found.client, "person": found.person}
        self._save(item, reading, Values(reading, counted=True), SAVED, None)

    def _keep_own_words(self, item, reading):
        """A note or an email: the client, the date and the own words are saved at once, and what the AI made of them waits for a person (section 11, version 1.46).
        Not while automatic saving is off, not without one clear client, and not for words with bank details or with an order to the AI."""
        if not made_from_words(reading) or reading["type"] != NOTE and files.kind_of(item["name"]) != ".eml":
            return
        if not self.gate.may_work_alone(PAPERS_AND_NOTES) or reading["order"] or reading["bank_details"] or reading["same_file"] or self._check_1(reading, Values(reading, counted=True), False):
            return
        note = reading["note"]
        client = reading["client"]["client"] if reading["type"] == NOTE else self.found(reading, Values(reading, counted=True)).client
        words = note.get("text") or files.own_words(item["name"], saves.read(self.intake.folder / item["file"]))
        words = " ".join(words.split())
        words = words if len(words) <= LONGEST_OWN_WORDS else f"{words[:LONGEST_OWN_WORDS]} {say('rest_in_the_email')}"
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            note["kept"] = self.contacts.keep(db, client, words, note, note.get("writer") or self.person_of(item["who"]), _source(item), item["id"], self.team_leader if item["who"] == INCOMING else None, not self._is_possible(client))
            self.log.add(THE_AI, "Saved alone", client, say("words_kept"), stamp(self.clock()), db)

    def _is_for_the_section(self, item, reading):
        """An email of one clear possible client, with nothing in it that the CRM itself must handle: no sign of a complaint, no danger and no wish for support. The rest was looked at before the own words were kept."""
        note = reading.get("note") or {}
        if not note.get("kept") or not item["file"] or reading["type"] == NOTE:
            return False
        return self._is_possible(self.found(reading, Values(reading, counted=True)).client) and not any(note.get(key) for key in ("complaint", "complaint_doubt", "danger", "support")) and not reading.get("suspicion")

    def _leave_to_the_section(self, item, reading):
        """The email is in the record with its own words. "New clients" answers it, so nobody confirms it a second time here. Code writes these facts, and not the AI."""
        client = self.found(reading, Values(reading, counted=True)).client
        with self.database.change() as db:
            db.execute("UPDATE contacts SET how = 'Email', direction = 'From client', reason = 'Other' WHERE contact_id = ?", (reading["note"]["kept"]["contact"],))
            db.execute("UPDATE added SET state = ?, client_id = ?, reading = ? WHERE id = ?", (SAVED, client, json.dumps(reading, ensure_ascii=False), item["id"]))

    def _ask_before_saving(self, item, reading):
        """A needed detail is surely missing on a form. So nobody is a client yet, and New Business already gets the task to ask for it."""
        empty = _empty(reading)
        if reading["type"] == FORM and any((person, key) in empty for person, key, _ in needed(reading)):
            missing = [f"{name} of {person}" if person else name for person, key, name in needed(reading) if (person, key) in empty]
            missing += [name for name in missing_on_form(reading, Values(reading, counted=True))[0] if name not in missing]
            with self.database.change() as db:
                self._task(db, None, say("task_missing_on_form", names=", ".join(missing)), days.due(rule("days_complete_application")), item)

    def _add_empty_boxes(self, reading):
        """A needed detail that was not read becomes an empty box, so that a person only fills in this one. The same for a filled box that the AI left out."""
        there = {(one["person"], one["key"]) for one in reading["values"]}
        for person, key, name in dict.fromkeys([*needed(reading), *map(tuple, reading.get("left_out") or ())]):
            if key != "person" and (person, key) not in there:
                there.add((person, key))
                reading["values"].append({"key": key, "name": name, "value": "", "person": person, "second": "", "place": ""})

    def _same_file(self, item):
        """The number of a paper that we hold already with exactly the same content."""
        if not item["file"]:
            return None
        data = saves.read(self.intake.folder / item["file"])
        for row in self.database.rows("papers"):
            place = self.intake.place_of(row["file"])
            if place.is_file() and place.stat().st_size == len(data) and saves.read(place) == data:
                return row["paper_id"]
        return None

    # A person confirms, corrects or rejects

    def corrected(self, reading, typed, kind=None, client=None, note=None):
        """The reading with what the person typed: {(person or nothing, name of the detail): text}. Also gives each suggestion with the decision."""
        new, suggestions = deepcopy(reading), []
        new["type"] = kind if kind in papers.TYPES and FORM not in (kind, reading["type"]) else reading["type"]
        suggestions += [_decided("Type of paper", reading["type"], "", new["type"])] if reading["type"] != NOTE and not reading.get("typed") else []
        details = papers.TYPES[new["type"]][1] if new["type"] != NOTE else {}
        if new["type"] != reading["type"]:
            new["values"] = [one for one in new["values"] if one["person"] or one["key"] in details]
            new["values"] += [{"key": key, "name": detail.name, "value": "", "person": None, "second": "", "place": ""} for key, detail in details.items() if key not in {one["key"] for one in new["values"]}]
        old_names = {}
        for one in new["values"]:
            if _undecided(one) and (one["person"], one["key"]) not in typed:  # nobody has said which reading is right, so both stay
                one["old"] = one["value"]
                continue
            text = self._tidy(one["key"], typed.get((one["person"], one["key"]), one["value"]))
            if one["value"] not in (None, ""):
                suggestions.append(_decided(one["name"] + (f" of {one['person']}" if one["person"] else ""), one["value"], one["place"], text))
            if one["key"] == "full_name" and one["person"]:
                old_names[one["person"]] = text or one["person"]
            one["old"], one["value"], one["second"] = one["value"], text, None
        _follow_new_names(new["values"], old_names)
        for one in new["values"]:
            one["person"] = old_names.get(one["person"], one["person"])
            del one["old"]
        new["empty"] = [[old_names.get(person, person), key] for person, key in new.get("empty") or ()]
        if reading["type"] != FORM:
            suggested = (reading["client"] or {}).get("client")
            client = (client if client is not None else suggested or "").strip().upper()
            suggestions += [_decided("Client ID", suggested, "", client)] if suggested else []
            person = reading["client"].get("person") if suggested and client == suggested else self._person(client, Values(new).get("full_name"))
            new["client"] = (reading["client"] or {}) | {"client": client, "person": person}
        if new["type"] == LETTER and not new.get("note"):
            new["note"] = blank(LETTER)
        if new.get("note") and note:
            suggestions += self._corrected_note(new["note"], note)
        return new, suggestions

    def _corrected_note(self, note, typed):
        """Puts what the person typed into the entry. typed: {"how", "direction", "reason", "what_was_said": text, "tasks": [{"what", "due"}]}. Gives the suggestions with the decisions."""
        fields, task_name = self.fields.parts["contacts"].fields, self.fields.parts["tasks"].fields["what"].name
        suggestions = []
        for key in ("how", "direction", "reason", "what_was_said"):
            text = " ".join(typed[key].split())
            text = text if key == "what_was_said" or text in fields[key].choices else ""
            suggestions += [_decided(fields[key].name, note[key], "", text)] if note[key] else []
            note[key] = text
        tasks = [{"what": " ".join(one["what"].split()), "due": as_date(one["due"]) or " ".join(one["due"].split())} for one in typed["tasks"]]
        if note.get("complaint_doubt") and typed.get("complaint") in ("Yes", "No") and not note.get("passed"):
            note["complaint_answer"], note["complaint"] = typed["complaint"], typed["complaint"] == "Yes"
            suggestions += [("Complaint", say("may_be_a_complaint"), note["complaint_doubt"], "Not used", None)] if typed["complaint"] == "No" else []  # a yes is written down when it is passed on
        support = " ".join(typed.get("support", note["support"]).split())
        suggestions += [_decided("Support needed", note["support"], "", support)] if note["support"] else []
        note["support"] = support
        if note["called_back"]:
            note["called_back"] = typed.get("called_back") == "yes"
        for one, now in zip(note["tasks"], tasks):
            suggestions.append(_decided(task_name, f"{one['what']}, due {one['due'] or 'without a date'}", one.get("from"), now["what"] and f"{now['what']}, due {now['due']}"))
        note["tasks"], note["problem"] = [one for one in tasks if one["what"]], False
        return suggestions

    def confirm(self, number, account, seconds, typed, client=None, kind=None, different=False, way=None, note=None, original=None):
        """original: did the original come by post, Yes or No. way: for a change of contact details, how the person knows that the client asked for it. Gives the checks that still fail, and the client when it was saved."""
        item = self._waiting(number)
        if note:
            suspicion.keep_out(note["what_was_said"], *(one["what"] for one in note["tasks"]))
        reading, suggestions = self.corrected(item["reading"], typed, kind, client, note)
        if reading["type"] in PERMISSIONS and not support.decides(account):
            self._to_client_care(item, reading["type"], account)
        failed = self.failed_checks(reading, by_person=True, decided_different=different)
        if item["file"] and files.kind_of(item["name"]) != ".eml":
            item["original"] = original if original in ("Yes", "No") else item["original"]
            failed += [] if item["original"] else [Failed(0, say("original_needed"))]
        new = _new_details(reading)
        if reading["type"] == CHANGE_PAPER and not failed:
            problem = self.changes.check(reading["client"]["client"], reading["client"]["person"], new, way, self.sender(item))
            if problem:
                self.log.add(account, "Refused: a change of contact details", reading["client"]["client"], problem, stamp(self.clock()))
                failed = [Failed(4, problem)]
        if failed:
            return failed, None
        twins = []
        if different:
            values = Values(reading)
            twins = self.twins([(values.get("full_name", person), values.get("date_of_birth", person)) for person in values.persons()])
            suggestions += [_different(name, twin) for twin, name in twins]
        saved = self._save(item, reading, Values(reading), CONFIRMED, account, suggestions, seconds, way)
        with self.database.change() as db:
            self._not_the_same(db, saved, twins, account)
        return [], saved

    def keep_yes(self, number):
        """Somebody said that an email is a complaint, and another box still needs work. The answer counts at once, so that the complaint does not wait for the rest."""
        item = self._waiting(number)
        item["reading"]["note"] |= {"complaint_answer": "Yes", "complaint": True}
        self.intake.update(number, reading=json.dumps(item["reading"], ensure_ascii=False))

    def _not_the_same(self, db, client, twins, account):
        """The person answered this already, so the Today list does not ask again."""
        for twin, _ in twins:
            self.pairs.note(db, client, twin, DIFFERENT, say("decided_with_the_form"), account, stamp(self.clock()))

    def _to_client_care(self, item, kind, account):
        """Somebody else saw that a paper is a permission. Nothing is saved, and Client Care decides."""
        reading = item["reading"] | {"type": kind, "type_by_rule": kind}
        self._add_empty_boxes(reading)
        self.intake.update(item["id"], reading=json.dumps(reading, ensure_ascii=False), failed=json.dumps([one.words for one in self.failed_checks(reading)], ensure_ascii=False))
        self.log.add(account, "Passed a paper to Client Care", (reading["client"] or {}).get("client"), item["name"], stamp(self.clock()), groups=self.fields.paper_group(kind))
        raise ForClientCare

    def permissions_waiting(self, client):
        """The papers of this client in "Please check" that let somebody else speak."""
        return [item for item in self.intake.all() if item["state"] == CHECK and item["reading"]["type"] in PERMISSIONS and (item["reading"]["client"] or {}).get("client") == client]

    def sender(self, item):
        """The email address behind a saved email, or nothing for a paper."""
        return files.sender(item["name"], saves.read(self.intake.folder / item["file"])) if item["file"] else None

    def _waiting(self, number):
        item = self.intake.get(number)
        if item["state"] != CHECK:
            raise AlreadyDone
        return item

    def reject(self, number, account, seconds):
        """Not used: the paper is closed, and nothing of it is saved."""
        item = self._waiting(number)
        reading = item["reading"]
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            self._take(db, item, NOT_USED, None)
            for part in ("contacts", "tasks"):  # the own words that were kept until now
                db.execute(f"UPDATE {part} SET _hidden = 1 WHERE _item = ?", (number,))
            note, fields = reading.get("note"), self.fields.parts["contacts"].fields
            self.add_suggestions(db, None, _about(item), ([("Type of paper", reading["type"], "", "Not used", None)] if reading["type"] != NOTE and not reading.get("typed") else []) + (
                [(fields[key].name, note[key], "", "Not used", None) for key in ("how", "direction", "reason", "what_was_said") if note[key]] if note else []) + (
                [("Complaint", say("may_be_a_complaint"), "", "Not used", None)] if note and note["complaint"] and not note.get("passed") else []) + (
                [("Client ID", reading["client"]["client"], "", "Not used", None)] if (reading["client"] or {}).get("client") else []) + [
                (one["name"], one["value"], one["place"], "Not used", None) for one in reading["values"] if one["value"]], account, seconds)

    def same_person(self, number, account, seconds, client):
        """A person says that a form is from a client that we know. The form is filed there, and no client is added."""
        item = self._waiting(number)
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            self._take(db, item, CONFIRMED, client)
            self._file(db, item, item["reading"], client, None, Values(item["reading"]), account)
            self.add_suggestions(db, client, _about(item), [("Same person?", f"This may be the same person as {client}", "", "Taken", None)], account, seconds, item["id"])

    def _tidy(self, key, text):
        text = " ".join(str(text or "").split())
        return as_date(text) or text if key in ("date_of_birth", "issue_date", "expiry_date", "director_since") else text

    def _person(self, client, name):
        return next((row["person_id"] for row in self.database.rows("people") if row["client_id"] == client and pieces(row["full_name"]) == pieces(name or "")), None)

    # Saving, all together or not at all

    def _take(self, db, item, state, client):
        """The first one who comes here saves. For anybody else it was already done."""
        done = db.execute("UPDATE added SET state = ?, client_id = ? WHERE id = ? AND state NOT IN (?, ?, ?)", (state, client, item["id"], SAVED, CONFIRMED, NOT_USED))
        if not done.rowcount:
            raise AlreadyDone
        # The task from before there was a client: what was missing was filled in, or the form is not used
        db.execute("UPDATE tasks SET status = 'Done', client_id = ? WHERE _item = ? AND client_id IS NULL AND owner = ?", (client, item["id"], NEW_BUSINESS))

    def _save(self, item, reading, values, state, account, suggestions=(), seconds=None, way=None):
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            client = self.database.next_id(db, "clients", "FW", FIRST_NEW_CLIENT) if reading["type"] == FORM else reading["client"]["client"]
            new = _new_details(reading) if reading["type"] == CHANGE_PAPER else {}
            to_leader = new and self.changes.is_second(client, new) and account["job"] != self.changes.confirmer(client)
            self._take(db, item, WITH_LEADER if to_leader else state, client)
            if reading.get("note") and item["file"] and self._is_possible(client):  # New Business answers, in the section
                reading["note"]["tasks"] = [one for one in reading["note"]["tasks"] if not is_reply(one["what"])]
            entry = self.contacts.save(db, client, reading["note"], reading["note"].get("writer") or self.person_of(item["who"]), _source(item), item["id"], owner=NEW_BUSINESS if item["file"] and self._is_possible(client) else self.team_leader if item["who"] == INCOMING else None, day=reading["note"].get("day")) if reading.get("note") else None
            db.execute("UPDATE added SET reading = ? WHERE id = ?", (json.dumps(reading, ensure_ascii=False), item["id"]))
            if reading.get("typed"):  # no paper to file
                done = None
                self._change_or_ask(db, item, reading, client, new, way, account, None, to_leader)
            elif reading["type"] == NOTE:
                done = entry
            elif reading["type"] == FORM:
                done = self._new_client(db, item, reading, client, values, account)
            else:
                paper = self._file(db, item, reading, client, reading["client"].get("person"), values, account)
                if reading["type"] in PERMISSIONS:
                    self.database.add_inside(db, "permissions", of_item=item["id"], permission_id=self.database.next_id(db, "permissions", "R"), client_id=client, person=values.get("may_speak"), kind=PERMISSIONS[reading["type"]],
                                             checked_on=TODAY.isoformat(), checked_by=account["person"])
                done = f"Filed a paper of the type {reading['type']}, as {paper}" + (f". {entry}" if entry else "")
                if new:
                    self._change_or_ask(db, item, reading, client, new, way, account, paper, to_leader)
            if account:
                self.add_suggestions(db, client, _about(item), suggestions, account, seconds, item["id"])
            else:
                self.did_alone(db, client, done, item)
        return client

    def _change_or_ask(self, db, item, reading, client, new, way, account, paper, to_leader):
        person, now = reading["client"]["person"], stamp(self.clock())
        if to_leader:
            self.changes.ask_the_team_leader(db, client, person, new, way, account, now, item["id"])
        else:
            self.changes.make(db, client, person, new, way, account, now, paper)

    def _file(self, db, item, reading, client, person, values, account):
        paper = self.database.next_id(db, "papers", "D", 3001)
        self.database.add_inside(db, "papers", of_item=item["id"], paper_id=paper, client_id=client, person_id=person, type=reading["type"], issue_date=values.get("issue_date"), expiry_date=values.get("expiry_date"),
                                 added_on=TODAY.isoformat(), added_by=account["person"] if account else item["who"], file=item["file"], original_by_post=item["original"] or "Not recorded", came_with_email=item["came_with"])
        return paper

    def _new_client(self, db, item, reading, client, values, account):
        whole = values.of(None)
        stored = {key: whole[key] for key in ("client_name", "client_type", "product", "country", "main_contact", "email", "phone", "prefers", "how_met", "source_of_wealth", "regulated") if whole.get(key)}
        self.database.add_inside(db, "clients", of_item=item["id"], client_id=client, status=possible.NOT_OPEN_YET, amount=_number(whole.get("amount")), **stored)
        numbers = {}
        for n, person in enumerate(values.persons(), 1):
            details = values.of(person)
            numbers[person] = f"{client}-{n}"
            self.database.add_inside(db, "people", of_item=item["id"], person_id=numbers[person], client_id=client, share_owned=_number(details.get("share_owned")),
                                     **{key: details[key] for key in ("role", "full_name", "date_of_birth", "nationality", "country", "address", "job") if details.get(key)})
        if not item["file"]:  # typed in by hand. The section asks for the papers and for what is missing
            return f"Added a new client, {client}"
        self._file(db, item, reading, client, None, values, account)
        due = days.due(rule("days_complete_application"))  # no task for the papers, because the section "New clients" asks for them
        missing, not_read = missing_on_form(reading, values)
        if not_read and not account:  # a person who confirmed the form has looked at it already
            self._task(db, client, say("task_could_not_read", names=", ".join(not_read)), due, item)
        if missing:
            self._task(db, client, say("task_missing_on_form", names=", ".join(missing)), due, item)
        if reading["is_picture"] and not account:
            for one in values.all:
                if one["person"] or one["key"] in stored or one["key"] == "amount":
                    db.execute("INSERT INTO not_confirmed VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (client, "people" if one["person"] else "clients", numbers.get(one["person"], client), one["key"], one["name"], one["person"], str(one["value"]), one["place"]))
            self._task(db, client, say("task_confirm_scan"), due, item)
        return f"Added a new client, {client}"

    def _task(self, db, client, what, due, item):
        self.contacts.task(db, client, what, NEW_BUSINESS, due, f"The file {item['name']}", item["id"], self.person_of(item["who"]))

    def typed_in(self, whole, people, account, different=False):
        """A new client that New Business types in by hand. whole: {key: text}. people: one dict of texts for each person. Gives the checks that fail, and the client when it was saved."""
        listed, values, names = {part: self.fields.parts[part].fields for part in ("clients", "people")}, [], []
        for n, person in enumerate(people, 1):
            name = " ".join(person.get("full_name", "").split()) or f"person {n}"
            names.append(name if name not in names else f"{name} (person {n})")
            values += [{"key": key, "name": listed["people"][key].name, "value": self._tidy(key, text), "person": names[-1]} for key, text in person.items()]
        written = [person["full_name"].strip() for person in people if person.get("full_name", "").strip()]
        own = {"client_name": whole.get("client_name") if whole.get("client_type") in ("Company", "Trust") else joint_name([" ".join(name.split()) for name in written]) if written else "",
               "country": whole.get("country") or next((person["country"] for person in people if person.get("country")), "")}
        values = [{"key": key, "name": listed["clients"][key].name, "value": self._tidy(key, text), "person": None} for key, text in (whole | own).items()] + values
        reading = {"type": FORM, "type_by_rule": FORM, "is_picture": False, "values": [one | {"second": None, "place": ""} for one in values], "client": None, "order": "", "bank_details": False, "typed_in": True}
        failed = self.failed_checks(reading, by_person=True, decided_different=different)
        failed += [Failed(2, say("missing", detail=f"{name} of {person}")) for person in names for key, name in (("full_name", "Full name"), ("date_of_birth", "Date of birth"), ("address", "Address"))
                   if not Values(reading).get(key, person) and say("missing", detail=f"{name} of {person}") not in [one.words for one in failed]]
        if failed:
            return failed, None
        held = Values(reading)
        twins = self.twins([(held.get("full_name", person), held.get("date_of_birth", person)) for person in names]) if different else []
        now = stamp(self.clock())
        with self.database.change() as db:
            number = db.execute("INSERT INTO added (name, who, added_at, state, reading) VALUES (?, ?, ?, ?, ?)", ("New client typed in", account["name"], now, CHECK, json.dumps(reading, ensure_ascii=False))).lastrowid
        client = self._save(self.intake.get(number), reading, Values(reading), CONFIRMED, account, [_different(name, twin) for twin, name in twins])
        with self.database.change() as db:
            self._not_the_same(db, client, twins, account)
            self.log.add(account, "Typed in a new client", client, "", now, db)
        return [], client

    # The two formats for the AI control centre, and the five more facts of each line

    @staticmethod
    def _line_numbers(db):
        return [row[0] for part in ("ai_saves", "suggestions") for row in db.execute(f"SELECT line_number FROM {part}") if row[0] is not None]

    def missing_lines(self):
        """The numbers of the lines that somebody deleted outside the app. The last number stands in the same file: whoever puts that back too leaves no trace here, but the record still names each paper that was saved."""
        with self.database.change() as db:
            stored, there = db.execute("SELECT number FROM last_line").fetchone(), set(self._line_numbers(db))
        return [number for number in range(1, max([*there, stored[0] if stored else 0], default=0) + 1) if number not in there]

    def _facts(self, db, made_by):
        """The number counts up without a gap across both formats. It is given only here, when a line is saved."""
        stored = db.execute("SELECT number FROM last_line").fetchone()
        last = max([*self._line_numbers(db), stored[0] if stored else 0], default=0)
        db.execute("INSERT OR REPLACE INTO last_line VALUES (1, ?)", (last + 1,))
        used = settings()
        return {"line_number": last + 1, "job": PAPERS_AND_NOTES, "made_by": made_by, "model": used["model"], "rules_version": VERSION}

    def did_alone(self, db, client, done, item, checks=None):
        """The 8 lines of what the AI did alone. checks: which fixed checks were true, when they are not the save checks."""
        self.log.add(THE_AI, "Saved alone", client, done, stamp(self.clock()), db, groups=self.fields.paper_group(item["reading"]["type"]).replace("B", ""))
        number = self.database.next_id(db, "ai_saves", "B")
        db.execute("UPDATE added SET save_id = ? WHERE id = ?", (number, item["id"]))
        chosen, due = (int(number[1:]) - 1) % rule("second_check_every") == 0, days.due(rule("second_check_days"))
        check = "Not needed" if not chosen else f"{CHECK_NEEDED} by {day(due)}" if due else f"{CHECK_NEEDED}. {days.not_known()}"
        self.database.add_inside(db, "ai_saves", save_id=number, tool="CRM", saved_on=stamp(self.clock()), what_was_done=done, client_id=client, from_what=_source(item) + (f", added by {item['who']}" if item["file"] else ""),
                                 checks_true=checks or say("all_save_checks"), second_check=check, undone="No", **self._facts(db, "Both"))

    def add_suggestions(self, db, client, about, suggestions, account, seconds, of_item=None, made_by=None, job=None):
        """The 7 lines of what the AI suggested and what the person decided. In the record, each changed value has a row, and the others stand together."""
        same = {}
        for detail, value, _, decided, changed_to in suggestions:
            group = self.fields.group_of_ai_row({"detail": detail, "about": about, "suggested": value, "changed_to": changed_to})
            if decided == "Changed":
                self.log.add(account, "Corrected what the AI prepared", client, f"{about}. {detail}", stamp(self.clock()), db, value, changed_to, group)
            else:
                same.setdefault((decided, group), []).append(detail)
        for (decided, group), details in same.items():
            self.log.add(account, "Confirmed what the AI prepared" if decided == "Taken" else "Did not use what the AI prepared", client, f"{about}. {', '.join(details)}", stamp(self.clock()), db, groups=group)
        for detail, value, words, decided, changed_to in suggestions:
            self.database.add_inside(db, "suggestions", of_item=of_item, suggestion_id=self.database.next_id(db, "suggestions", "U"), client_id=client, tool=f"CRM, {settings()['model']}", suggested_on=stamp(self.clock()),
                                     about=about, detail=detail, suggested=str(value), from_words=words or None, decided=decided, changed_to=changed_to, decided_by=account["person"], seconds=seconds,
                                     **self._facts(db, made_by or ("Fixed rule" if detail in FOUND_BY_RULE else "AI model")) | ({"job": job or PREPARED_CHANGES} if job or detail in PREPARED else {}))

    def checker(self, item, job_of):
        """The job that does the second check: one who may open the paper, and never the person who added it. job_of: gives the job of a sign-in name."""
        first, other = rule("second_check_by")["F" if self.fields.paper_group(item["reading"]["type"]) == "F" or self._is_possible(item["client_id"]) else "E"]
        return other if job_of(item["who"]) == first else first

    def second_check(self, number, account, kind=None):
        """Right, or wrong with one of the 9 kinds. There is no free text."""
        if kind is not None and kind not in WRONG:
            raise KindNeeded
        with self.database.change() as db:
            done = db.execute(f"UPDATE ai_saves SET second_check = ? WHERE save_id = ? AND second_check LIKE '{CHECK_NEEDED}%'",
                              (f"{'Wrong: ' + kind if kind else 'Right'}. Checked by {account['person']} on {day(TODAY.isoformat())}", number))
            if not done.rowcount:
                raise AlreadyDone
            row = db.execute("SELECT * FROM ai_saves WHERE save_id = ?", (number,)).fetchone()
            self.log.add(account, "Second check", row["client_id"], f"{number}: {'Wrong: ' + kind if kind else 'Right'}", stamp(self.clock()), db)

    # A change of contact details, by hand or waiting for the team leader

    def change_by_hand(self, client, person, new, way, account, to_leader=False):
        """new: {"address", "phone" or "email": new value}. to_leader: the team leader must confirm it, also when it is the first change. Gives why it was refused, or nothing."""
        new = {key: self._tidy(key, value) for key, value in new.items() if key in KINDS and self._tidy(key, value)}
        wrong = self._check_3({}, Values({"values": [{"key": key, "name": KINDS[key], "value": value, "person": None, "second": None} for key, value in new.items()]}))
        problem = wrong[0].words if wrong else self.changes.check(client, person, new, way)
        now = stamp(self.clock())
        if problem:
            self.log.add(account, "Refused: a change of contact details", client, problem, now)
            return problem
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            if (to_leader or self.changes.is_second(client, new)) and account["job"] != self.changes.confirmer(client):
                self.changes.ask_the_team_leader(db, client, person, new, way, account, now)
            else:
                self.changes.make(db, client, person, new, way, account, now)
        return None

    def team_leader_decides(self, number, account, confirmed):
        change = self.changes.waiting(number)
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            if not change or not self.changes.close(db, number, "Confirmed" if confirmed else "Not used"):
                raise AlreadyDone
            now = stamp(self.clock())
            if confirmed:
                paper = db.execute("SELECT paper_id FROM papers WHERE _item = ?", (change["added_id"],)).fetchone() if change["added_id"] else None
                self.changes.make(db, change["client_id"], change["person_id"], change["new"], change["way"], account, now, paper and paper[0], asked_by=change["who"])
            else:
                self.log.add(account, "Did not confirm a change of contact details", change["client_id"], ", ".join(KINDS[key] for key in change["new"]), now, db)
            db.execute("UPDATE added SET state = ? WHERE id = ?", (CONFIRMED if confirmed else "Filed. The change was not confirmed", change["added_id"]))

    # Undo

    def why_not_undo(self, item):
        """Nothing when Undo is possible."""
        if item["state"] not in (SAVED, CONFIRMED):
            return say("nothing_to_undo")
        if (item["reading"].get("note") or {}).get("portal"):
            return say("portal_message_stays")
        if item["reading"]["type"] == CHANGE_PAPER:
            return say("undo_not_for_changes")
        if item["reading"]["type"] == FORM and self._others_worked_on(item):
            return say("undo_others_worked")
        return None

    def _others_worked_on(self, item):
        if not any(row["client_id"] == item["client_id"] and row["_item"] == item["id"] for row in self.database.rows("clients")):
            return False  # the form was filed with a client that we knew
        return any(row.get("client_id") == item["client_id"] and row["_item"] != item["id"] for part in self.fields.parts if part != "ai_saves" for row in self.database.rows(part)) or any(
            row["client_id"] == item["client_id"] and row["status"] == "Done" for row in self.database.rows("tasks"))

    def undo(self, number, account, why):
        """why: one of WHY_UNDO. There is no free text. Everything from this paper leaves every list and answer. Nothing is deleted, and the numbers are not used again."""
        item = self.intake.get(number)
        if item["state"] == UNDONE:
            raise AlreadyDone
        if reason := self.why_not_undo(item):
            raise CannotUndo(reason)
        if why not in WHY_UNDO:
            raise WhyNeeded
        now = stamp(self.clock())
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            # The file can be added again, so its print no longer counts
            if not db.execute("UPDATE added SET state = ?, print = 'undone ' || id, problem = ? WHERE id = ? AND state = ?", (UNDONE, f"Undone by {account['person']}. {why}", number, item["state"])).rowcount:
                raise AlreadyDone
            for part in self.fields.parts:
                if part not in ("ai_saves", "suggestions"):  # these two are the record of what happened
                    db.execute(f'UPDATE "{part}" SET _hidden = 1 WHERE _item = ?', (number,))
            if closed := (item["reading"].get("note") or {}).get("closed"):
                self.contacts.open_again(db, closed)
            db.execute("DELETE FROM not_confirmed WHERE client_id = ? AND ? IN (SELECT client_id FROM clients WHERE _hidden = 1)", (item["client_id"], item["client_id"]))
            db.execute("UPDATE ai_saves SET undone = ? WHERE save_id = ?", (f"By {account['person']} on {day(now)}. {why}", item["save_id"]))
            self.log.add(account, "Undo", item["client_id"], f"{item['reading']['type']}. {_source(item)}. {why}", now, db, groups=self.fields.paper_group(item["reading"]["type"]).replace("B", ""))

    # Details of a new client from a scan: "Not confirmed yet"

    def not_confirmed(self, client):
        with self.database.change() as db:
            return [dict(row) for row in db.execute("SELECT rowid AS number, * FROM not_confirmed WHERE client_id = ? ORDER BY rowid", (client,))]

    def confirm_details(self, client, account, seconds, typed, different=False):
        """typed: {number of the row: text}. After a new name or date of birth, the search for a second record runs again. Gives the checks that still fail."""
        rows = self.not_confirmed(client)
        if not rows:
            raise AlreadyDone
        names = {}
        for row in rows:
            row["old"], row["value"] = row["value"], self._tidy(row["key"], typed.get(row["number"], row["value"]))
            if row["key"] == "full_name":
                names[row["old"]] = row["value"] or row["old"]
        suggestions = [_decided(row["name"] + (f" of {row['person']}" if row["person"] else ""), row["old"], row["place"], row["value"]) for row in rows]
        _follow_new_names(rows, names)
        values = Values({"values": [row | {"second": None} for row in rows]})
        failed = self._check_3({"type": FORM}, values)
        twins = [twin for twin in self.twins([(values.get("full_name", person), values.get("date_of_birth", person)) for person in values.persons()]) if twin[0] != client]
        if twins and not different:
            failed.append(Failed(1, _maybe_the_same(twins), tuple(twins)))
        for person in values.persons():
            failed += [Failed(2, say("missing", detail=f"{name} of {person}")) for key, name in (("full_name", "Full name"), ("date_of_birth", "Date of birth"), ("address", "Address")) if not values.get(key, person)
                       and any(row["person"] == person and row["key"] == key for row in rows)]
        if failed:
            return failed
        suggestions += [_different(name, twin) for twin, name in twins]
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("DELETE FROM not_confirmed WHERE client_id = ?", (client,)).rowcount:
                raise AlreadyDone
            for row in rows:
                value = row["value"] or None
                own_id = "client_id" if row["part"] == "clients" else "person_id"
                db.execute(f'UPDATE "{row["part"]}" SET "{row["key"]}" = ? WHERE {own_id} = ?', (_number(value) if row["key"] in ("amount", "share_owned") else value, row["record"]))
            for old, new in names.items():
                db.execute("UPDATE tasks SET what = REPLACE(what, ?, ?) WHERE client_id = ?", (old, new, client))
            db.executemany("UPDATE tasks SET status = 'Done' WHERE client_id = ? AND what = ?", [(client, words) for words in every_version("task_confirm_scan")])
            self.add_suggestions(db, client, f"The scanned form of {client}", suggestions, account, seconds)
            self._not_the_same(db, client, twins, account)
        return []


def made_from_words(reading):
    """Did the AI write an entry from a note, an email or a letter? An order in the Ask box, such as "Remind me on Friday", is none."""
    return bool(reading.get("note")) and not reading["note"].get("only_tasks") and not reading.get("typed")


def _new_details(reading):
    """The new contact details on a paper: {"address", "phone" or "email": new value}."""
    values = Values(reading)
    return {key: values.get(new) for new, key in CHANGES.items() if values.get(new)}


def may_speak(reading):
    """The person who wants to speak for the client, as the paper names them."""
    return Values(reading).get("may_speak")


def _about(item):
    return f"{item['reading']['type']} in Please check, the file {item['name']}" if item["file"] else f"{item['name']} in Please check"


def _source(item):
    return f"The file {item['name']}" if item["file"] else f"The note typed by {item['who']}"


def _decided(detail, value, words, text):
    """One suggestion of the AI, and what the person made of it."""
    if pieces(value) == pieces(text):
        return detail, value, words, "Taken", None
    return (detail, value, words, "Changed", text) if text else (detail, value, words, "Not used", None)


def _maybe_the_same(twins):
    return say("same_person", who=" or ".join(f"{name} ({client})" for client, name in twins))


def _different(name, client):
    return "Same person?", _maybe_the_same([(client, name)]), "", "Not used", None


def _follow_new_names(rows, names):
    """The client name and the main contact follow a corrected name of a person, when nobody typed something else there. names: {old: new}"""
    whole = " and ".join(names)
    for row in rows:
        if not row["person"] and row["key"] in FOLLOW_THE_NAME and row["value"] == row["old"]:
            if row["key"] == "client_name" and row["value"] in (joint_name(list(names)) if names else "", whole):
                row["value"] = joint_name(list(names.values()))
            else:
                row["value"] = names.get(row["value"], row["value"])


def _number(text):
    if text in (None, ""):
        return None
    number = float(str(text).replace(",", ""))
    return int(number) if number == int(number) else number


def missing_on_form(reading, values):
    """The details without a value that the save checks do not need: those that are missing on the form, and those that could not be read. Only the first ones are asked from the client."""
    kind = values.get("client_type")
    listed = [(None, key, name) for key, name in (("country", "Country"), ("amount", "Amount"), ("source_of_wealth", "Source of wealth"), ("main_contact", "Main contact"), ("phone", "Phone number"),
                                                   ("email", "Email address"), ("prefers", "How to contact the client"), ("how_met", "How we met"))]
    listed += [(None, "regulated", "Regulated firm?")] if kind == "Company" else []
    for person in dict.fromkeys(one["person"] for one in reading["values"] if one["person"]):
        listed += [(person, key, f"{name} of {person}") for key, name in (("full_name", "Full name"), ("date_of_birth", "Date of birth"), ("address", "Address"), ("country", "Country"), ("nationality", "Nationality"), ("job", "Job"))]
        listed += [(person, "role", f"Role of {person}")] if kind in ("Company", "Trust") else []
    empty, without = _empty(reading), [one for one in listed if not values.get(one[1], one[0])]
    return [name for person, key, name in without if (person, key) in empty], [name for person, key, name in without if (person, key) not in empty]


def _empty(reading):
    """{(person or nothing, key)} of the details whose place on the paper is empty (reading.py)."""
    return {tuple(one) for one in reading.get("empty") or ()}
