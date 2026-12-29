"""The files between the CRM and the client portal, both ways.

In: what a client did on the portal. Each file becomes a contact, a task, a prepared change or a paper. What is not in the agreed form is set aside, and nothing of it is saved.
Out: one file for each client and one for the door, every minute, all with the same time. They hold only the fields below. Nothing in them differs because a payment is on hold.
"""
import hashlib
import json
import re
import secrets
import threading
from pathlib import Path

from app import days, files, notes, papers, possible, rules, saves
from app.changes import KINDS
from app.intake import CHECK, FAILED, INCOMING, READ, READING, WAITING
from app.model import ModelStopped, settings
from app.pages import day as in_words
from app.rules import TODAY, stamp, value as rule
from app.saving import CONFIRMED, NOT_USED, NOTE, SAVED, AlreadyDone
from app.second import as_date
from app.texts import say
from app.updates import COMPLAINTS

HERE = Path(__file__).resolve().parent.parent
FROM, CLIENT = "The client portal", "The client, on the portal"  # in "Came from" of a task, and in "Written by" of a contact
CRM = {"person": "The CRM, from the client portal"}
HOW, CALLED = "Secure message", "way_called"
DANGER, PRESSURE, COMPLAINT, SUPPORT, DATA, LETTER, QUESTION, NOT_SORTED = "Danger", "Pressure by a caller", "Complaint", "Needs support", "Personal data", "Letter of somebody else", "Question", "Not sorted"
TASKS = {DANGER: "portal_danger", PRESSURE: "portal_pressure", SUPPORT: "portal_support", DATA: "portal_data", LETTER: "portal_letter", NOT_SORTED: "portal_not_sorted"}  # {what the portal says it is about: the task}
NAMES = ("clientcare", "teamleader", "complaints", "dpo", "service")  # nobody else gets anything from the portal
LEADER, SERVICE = "teamleader", "service"
STEPS = ("Acknowledgement sent", "Question sent, waiting for the client", "Client replied", "Waiting for a decision", "Final letter sent")  # the steps of a complaint that a client may read
WISHES = "Wishes form"
PHOTO, ADDRESS = "Photo ID", "Proof of address"
READINGS = ("full_name", "date_of_birth", "address")
SEES_WISHES = {"New joiner in Customer Services", "Customer Services adviser", "Customer Services team leader", "Client Care desk lead", "Data Protection Officer"}
EVERY, LONGEST, SHORT = 60, 20_000, 300  # seconds, characters of a message, characters of any other text
DAY = 86_400  # seconds. A paper of somebody without a client number is kept so long for the application that names it
APPLICATION, FILE = re.compile(r"[A-Z]\d{4,12}"), re.compile(r"[0-9a-f]{32}\.\w{2,5}")
RECEIVED, NEEDED, BEING_CHECKED, IS_OPEN, CLOSED = "Received", "We need something from you", "Being checked", "Open. You can register now", "Closed"  # all that a person who applies ever hears
TABLES = """CREATE TABLE IF NOT EXISTS portal_taken (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS portal_messages (item TEXT PRIMARY KEY, added_id INTEGER, contact_id TEXT, client_id TEXT, day TEXT, words TEXT, looked INTEGER);
CREATE TABLE IF NOT EXISTS portal_replies (contact_id TEXT PRIMARY KEY, answers TEXT);
CREATE TABLE IF NOT EXISTS portal_changes (id INTEGER PRIMARY KEY, client_id TEXT, field TEXT, old TEXT, new TEXT, asked_on TEXT, paper TEXT, decision TEXT, who TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS portal_papers (file TEXT PRIMARY KEY, added_id INTEGER, client_id TEXT, came REAL);
CREATE TABLE IF NOT EXISTS portal_applications (number TEXT PRIMARY KEY, added_id INTEGER, client_id TEXT, papers TEXT, day TEXT, settled INTEGER);
CREATE TABLE IF NOT EXISTS portal_wishes (id INTEGER PRIMARY KEY, client_id TEXT, file TEXT, day TEXT);
CREATE TABLE IF NOT EXISTS portal_asked (id INTEGER PRIMARY KEY, client_id TEXT, kind TEXT, day TEXT, papers TEXT);"""


class NotRight(Exception):
    """The file is not in the agreed form. The words never hold what stood in it."""


class NotFound(Exception):
    """No such change, wishes form or paper of the portal."""


def _text(item, key, longest=SHORT):
    found = item.get(key)
    if not isinstance(found, str) or not found.strip() or len(found) > longest:
        raise NotRight(key)
    return found.strip()


def _maybe(item, key):
    found = item.get(key)
    if found is not None and (not isinstance(found, str) or len(found) > SHORT):
        raise NotRight(key)
    return (found or "").strip()


def group_of(kind):
    """The name that the portal has for a type of paper. Nothing for a type that a client is not asked for there."""
    return ADDRESS if kind == ADDRESS else PHOTO


class Portal:
    def __init__(self, database, saving, passing, reader, staff_list, folder):
        self.database, self.saving, self.passing, self.reader, self.staff_list, self.intake, self.log = database, saving, passing, reader, staff_list, saving.intake, saving.log
        self.inbox, self.papers = folder / "portal" / "inbox", folder / "portal" / "papers"
        self.out = HERE / settings()["portal"] if settings()["portal"] else None  # the inbox of the portal's file maker. Without it nothing is written
        self.one_at_a_time = threading.Lock()
        for place in (self.inbox, self.papers):
            place.mkdir(parents=True, exist_ok=True)
        with database.change() as db:
            for one in TABLES.split(";"):
                db.execute(one)
            if "came" not in {row["name"] for row in db.execute("PRAGMA table_info(portal_papers)")}:  # the file was made by an older version
                db.execute("ALTER TABLE portal_papers ADD COLUMN came REAL")
        saving.sent_by, saving.applied = self.sent_by, self.applied

    def _all(self, table, client_id=None):
        with self.database.change() as db:
            return [dict(row) for row in db.execute(f"SELECT rowid, * FROM {table} ORDER BY rowid") if client_id in (None, row["client_id"])]

    def _now(self):
        return stamp(self.saving.clock())

    def start(self):
        def every(*work):
            wait = threading.Event()
            while True:
                for one in work:
                    try:
                        one()
                    except Exception as error:  # the next minute tries it again
                        print(f"The files of the client portal: {type(error).__name__}")
                wait.wait(EVERY)
        threading.Thread(target=every, args=(self.take_all, self.write), daemon=True).start()
        threading.Thread(target=every, args=(self.look_for_complaints,), daemon=True).start()  # apart, because the AI model can take long

    # What the portal sends

    def take_all(self):
        with self.one_at_a_time:
            for file in sorted(self.inbox.glob("*.json"), key=lambda one: one.stat().st_mtime_ns):
                self._take(file, self._item)
            for beside in sorted(self.papers.glob("*.json"), key=lambda one: one.stat().st_mtime_ns):
                self._take(beside, self._paper)
            self._settle()
            self._drop_unnamed()

    def _take(self, file, work):
        """The file is taken once, also when the CRM is closed before the file is deleted."""
        beside = file.with_suffix("") if work == self._paper else None  # the paper itself
        with self.database.change() as db:
            known = db.execute("SELECT 1 FROM portal_taken WHERE name = ?", (file.name,)).fetchone()
        if not known:
            try:
                item = json.loads(saves.read(file))
                if not isinstance(item, dict):
                    raise NotRight("no item")
                after = work(item, file)
            except (NotRight, ValueError) as problem:
                self._set_aside(file, beside, problem if isinstance(problem, NotRight) else "not whole")
                return
            if after:
                after()
        for one in (beside, file):  # the line last, so that a paper never stands there without it
            if one and one.exists():
                saves.delete(one)

    def _set_aside(self, file, beside, problem):
        aside = file.parent / "not taken"
        aside.mkdir(exist_ok=True)
        for one in (beside, file):
            if one and one.exists():
                saves.rename(one, aside / one.name)
        self.log.add(CRM, "Refused", None, f"A file of the client portal was not in the agreed form: {problem}", self._now())

    def _client(self, item):
        """The client and the day of an item. A day that has not come yet counts as today."""
        client = _text(item, "client")
        if not self.saving.is_client(client):
            raise NotRight("client")
        return client, self._day(item)

    def _day(self, item):
        at = _text(item, "at")
        day = as_date(at[:10])
        if day != at[:10]:
            raise NotRight("at")
        return min(day, TODAY.isoformat())

    def _item(self, item, file):
        if item.get("kind") == "application":
            return self._application(item, file)
        client, day = self._client(item)
        work = {"message": self._message, "change": self._change, "case": self._case, "stop": self._stop, "reply back": self._reply_back}.get(item.get("kind"))
        if not work:
            raise NotRight("kind")
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            after = work(db, item, client, day)
            db.execute("INSERT INTO portal_taken VALUES (?)", (file.name,))
        return after

    def _people(self, to):
        """The names in "to" are data. They give nobody access, and an unknown one is dropped."""
        there = {row[0]: row[1] for row in self.staff_list}
        found = list(dict.fromkeys(there[name] for name in to if name in NAMES and name in there)) if isinstance(to, list) and all(isinstance(name, str) for name in to) else []
        return found or [there[LEADER]]

    def _task(self, db, client, what, owner, due=None, item=None):
        return self.saving.contacts.task(db, client, what, owner, due or TODAY.isoformat(), FROM, item, CLIENT)

    def _message(self, db, item, client, day):
        """One contact, and a task for each person named. The words are saved as the client wrote them, and code does it, not the AI."""
        words, number = _text(item, "words", LONGEST), _text(item, "item")
        if db.execute("SELECT 1 FROM portal_messages WHERE item = ?", (number,)).fetchone():
            return None
        about = item.get("about") if item.get("about") in (*TASKS, COMPLAINT, QUESTION) else NOT_SORTED
        people, urgent = self._people(item.get("to")), about in (DANGER, PRESSURE)
        note = notes.blank(HOW, words) | {"what_was_said": words, "text": words, "reason": "Other", "writer": CLIENT, "day": day, "portal": about, "complaint": about == COMPLAINT}
        note |= {"danger": True, "danger_words": words[:SHORT], "alert": people} if urgent else {"danger_words": words[:SHORT]} if note["danger"] else {}
        name = f"Message on the portal, {in_words(day)}"
        added = db.execute("INSERT INTO added (name, print, who, added_at, state, seconds, client_id) VALUES (?, ?, ?, ?, ?, 0, ?)",
                           (name, hashlib.sha256(f"portal {number}".encode()).hexdigest(), INCOMING, self._now(), SAVED, client)).lastrowid
        contact = self.database.next_id(db, "contacts", "H")
        self.database.add_inside(db, "contacts", of_item=added, contact_id=contact, client_id=client, date=day, how=HOW, direction="From client", what_was_said=words, reason="Other", written_by=CLIENT)
        reply = None
        for person in people if about != COMPLAINT else ():
            if about == QUESTION:
                reply = self._task(db, client, say("task_reply", how=HOW.lower()), person, days.due(rule("days_reply")), added)
            else:
                self._task(db, client, say(TASKS[about]), person, None, added)
        note["kept"] = {"contact": contact, "task": reply}
        note["tasks"] = [{"what": say("task_reply", how=HOW.lower()), "due": days.due(rule("days_reply")) or "", "from": ""}] if reply else []  # the same one, when a person confirms the entry later
        reading = {"type": NOTE, "type_by_rule": NOTE, "is_picture": False, "values": [], "client": {"client": client, "person": None, "several": []}, "order": papers.order_in(words), "bank_details": papers.shows_bank_details(words), "note": note}
        db.execute("UPDATE added SET reading = ? WHERE id = ?", (json.dumps(reading, ensure_ascii=False), added))
        db.execute("INSERT INTO portal_messages VALUES (?, ?, ?, ?, ?, ?, ?)", (number, added, contact, client, day, words, about == COMPLAINT))
        self.log.add(CRM, "Took a message from the portal", client, f"{contact}, {about}", self._now(), db)
        return lambda: self.passing.by_itself(added)

    def _change(self, db, item, client, day):
        field, new = item.get("field"), _text(item, "new")
        if field not in KINDS:
            raise NotRight("field")
        db.execute("INSERT INTO portal_changes (client_id, field, old, new, asked_on, paper) VALUES (?, ?, ?, ?, ?, ?)", (client, field, _maybe(item, "old"), new, day, _maybe(item, "paper")))
        self.log.add(CRM, "Prepared a change", client, KINDS[field], self._now(), db, None, new)

    def _case(self, db, item, client, day):
        """The client answered in the form for money that somebody asked them to move it. There are no own words."""
        _text(item, "what")
        for person in self._people(item.get("to")):
            self._task(db, client, say("portal_case", account=_maybe(item, "account") or "not given", amount=_maybe(item, "amount") or "not given"), person)
        self.log.add(CRM, "Took a warning from the portal", client, "Take money out", self._now(), db)

    def _stop(self, db, item, client, day):
        number = _text(item, "number")
        for person in self._people(item.get("to")):
            self._task(db, client, say("portal_stop", number=number), person)
        self.log.add(CRM, "Took a request to stop from the portal", client, number, self._now(), db)

    def _reply_back(self, db, item, client, day):
        """The last gate of the portal did not show a reply. The client saw nothing of it, and the entry says so."""
        number, reason = _text(item, "number"), _text(item, "reason")
        row = db.execute("SELECT what_was_said FROM contacts WHERE contact_id = ? AND client_id = ? AND for_client IS NOT NULL", (number, client)).fetchone()
        if not row:
            raise NotRight("number")
        words = say("portal_not_shown")
        if words not in row[0]:
            db.execute("UPDATE contacts SET what_was_said = ? WHERE contact_id = ?", (f"{row[0]} {words}", number))
        writer = next((one[1] for one in self.staff_list if one[0] == item.get("writer")), None) or self._people([])[0]
        self._task(db, client, say("portal_write_again", number=number, reason=reason), writer)
        self.log.add(CRM, "A reply was not shown on the portal", client, number, self._now(), db)

    # Papers

    def _paper(self, item, beside):
        applies = item.get("client") is None and item.get("for") == "application"  # somebody without a client number
        client, day = (None, self._day(item)) if applies else self._client(item)
        file = _text(item, "file")
        place = beside.with_suffix("")
        if file != place.name or not place.is_file():
            raise NotRight("file")
        data, ending = saves.read(place), files.kind_of(file)
        if item.get("type") == WISHES and client:
            self._file_wishes(client, day, file, data, beside.name)
            return
        name = f"{Path(_maybe(item, 'name').replace(chr(92), '/')).stem or 'Paper'}{ending}"  # the client's name for it is only text. The portal says what kind of file it is
        now, added = self._now(), None
        try:
            added = self.intake.add(name, data, INCOMING, now, in_words, "No")
        except files.NotReadable as problem:
            self.intake.refuse(name, INCOMING, now, str(problem))
            before = getattr(problem, "item", None)
            added = before if before and self._sent_before(before, client) else None  # the client sent the same paper a second time
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO portal_papers VALUES (?, ?, ?, ?)", (file, added, client, self.saving.clock()))
            db.execute("INSERT INTO portal_taken VALUES (?)", (beside.name,))
            self.log.add(CRM, "Took a paper from the portal", client, name, now, db)

    def _file_wishes(self, client, day, file, data, taken):
        """The portal's own code made this form. No AI reads it and no value is taken from it. The folder and the table are apart from the papers, because it names other people."""
        try:
            files.check(file, data)
        except files.NotReadable as problem:
            raise NotRight("file") from problem
        if files.kind_of(file) != ".pdf":
            raise NotRight("file")
        self.intake.folder.mkdir(parents=True, exist_ok=True)
        own = f"{hashlib.sha256(data + file.encode()).hexdigest()[:24]}.pdf"
        saves.write(self.intake.folder / own, data)
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO portal_wishes (client_id, file, day) VALUES (?, ?, ?)", (client, own, day))
            db.execute("INSERT INTO portal_taken VALUES (?)", (taken,))
            self._task(db, client, say("portal_wishes"), self._people([SERVICE])[0])
            self.log.add(CRM, "Filed a wishes form", client, "Filed by code, not read", self._now(), db)

    def sent_by(self, added):
        """The client whose own paper this is, or nothing."""
        with self.database.change() as db:
            row = db.execute("SELECT client_id FROM portal_papers WHERE added_id = ? AND client_id IS NOT NULL", (added,)).fetchone()
        return row[0] if row else None

    def _sent_before(self, added, client):
        return any(row["added_id"] == added and row["client_id"] == client for row in self._all("portal_papers"))

    # An application of somebody without a client number

    def _application(self, item, file):
        """The filled form goes in line like one that came by post. The papers came before it, each on its own, and wait for the client that a person makes out of the form."""
        number, form, listed, day = _text(item, "application"), _text(item, "form"), item.get("papers"), self._day(item)
        if not APPLICATION.fullmatch(number):
            raise NotRight("application")
        if not FILE.fullmatch(form) or not form.endswith(".pdf"):
            raise NotRight("form")
        if not isinstance(listed, list) or not all(isinstance(one, dict) and isinstance(one.get("file"), str) and FILE.fullmatch(one["file"]) and one.get("type") in (PHOTO, ADDRESS) for one in listed):
            raise NotRight("papers")
        place, now, added = self.papers / form, self._now(), None
        if any(one["number"] == number for one in self._all("portal_applications")):  # the same one a second time
            return lambda: place.exists() and saves.delete(place)
        if not place.is_file():
            raise NotRight("form")
        name = f"Application {number}.pdf"
        try:
            added = self.intake.add(name, saves.read(place), INCOMING, now, in_words, "No")
        except files.NotReadable as problem:
            self.intake.refuse(name, INCOMING, now, str(problem))
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO portal_applications VALUES (?, ?, NULL, ?, ?, 0)", (number, added, json.dumps([{"file": one["file"], "type": one["type"]} for one in listed]), day))
            db.execute("INSERT INTO portal_taken VALUES (?)", (file.name,))
            self.log.add(CRM, "Took an application from the portal", None, number, now, db)
        return lambda: saves.delete(place)

    def applied(self, added):
        """For the save checks: (number of the application, does it still wait for its form). The number is empty while no application names the paper. Nothing for every other item, and once the paper has its client."""
        rows = [row for row in self._all("portal_papers") if row["added_id"] == added]
        applications = self._all("portal_applications")
        if form := next((one["number"] for one in applications if one["added_id"] == added), None):
            return form, False
        if not rows or any(row["client_id"] for row in rows):
            return None
        one = next((one for one in applications for paper in json.loads(one["papers"]) if paper["file"] in {row["file"] for row in rows}), None)
        return (one["number"], not one["settled"]) if one else ("", True)

    def _papers_of(self, application):
        """[(what was asked for, the item)] of the papers that came."""
        there = {row["file"]: row["added_id"] for row in self._all("portal_papers")}
        return [(one["type"], item) for one in json.loads(application["papers"]) if there.get(one["file"]) and (item := self.intake.get(there[one["file"]]))]

    def _settle(self):
        """What a person decided about the form counts for its papers too. A form of a client whom we have leaves them to a person."""
        for one in self._all("portal_applications"):
            form = self.intake.get(one["added_id"]) if one["added_id"] else None
            if one["settled"] or not form or form["state"] not in (CONFIRMED, NOT_USED):
                continue
            new = form["client_id"] if form["state"] == CONFIRMED and self._made_from(form) else None
            files_of = [paper["file"] for paper in json.loads(one["papers"])]
            with self.database.change() as db:
                db.execute("BEGIN IMMEDIATE")
                if new:
                    db.executemany("UPDATE portal_papers SET client_id = ? WHERE file = ? AND client_id IS NULL", [(new, name) for name in files_of])
                db.execute("UPDATE portal_applications SET client_id = ?, settled = 1 WHERE number = ?", (new, one["number"]))
            for _, item in self._papers_of(one):
                if item["state"] == READ and form["state"] == CONFIRMED:
                    self.intake.finish(item["id"])
                elif item["state"] in (READ, WAITING) and form["state"] == NOT_USED:
                    self.intake.update(item["id"], state=NOT_USED)

    def _made_from(self, form):
        with self.database.change() as db:
            return bool(db.execute("SELECT 1 FROM clients WHERE client_id = ? AND _item = ?", (form["client_id"], form["id"])).fetchone())

    def _drop_unnamed(self):
        """Somebody sent a paper and never the application. After a day the paper and what was read from it are deleted."""
        named = {paper["file"] for one in self._all("portal_applications") for paper in json.loads(one["papers"])}
        rows = self._all("portal_papers")
        kept = {row["added_id"] for row in rows if row["client_id"] or row["file"] in named}
        for row in rows:
            if row["client_id"] or row["file"] in named or self.saving.clock() - (row["came"] or 0) <= DAY:
                continue
            item = self.intake.get(row["added_id"]) if row["added_id"] and row["added_id"] not in kept else None
            if item and item["state"] == READING:
                continue
            if item:
                if item["file"] and (self.intake.folder / item["file"]).exists():
                    saves.delete(self.intake.folder / item["file"])
                self.intake.update(item["id"], name="A paper from the portal", file=None, state=NOT_USED, reading=None, failed=None, problem=say("portal_no_application"))
            with self.database.change() as db:
                db.execute("DELETE FROM portal_papers WHERE file = ?", (row["file"],))
                self.log.add(CRM, "Deleted a paper from the portal", None, "Nobody sent an application with it", self._now(), db)

    def application_status(self, number, section):
        """One of five words. It is the view of somebody outside New Business, in which nothing shows that checks started or found something. That a person may be a client already is never told."""
        one = next((row for row in self._all("portal_applications") if row["number"] == number), None)
        if not one:
            raise NotFound
        form = self.intake.get(one["added_id"]) if one["added_id"] else None
        if not form or form["state"] not in (CONFIRMED, NOT_USED):
            return {"status": RECEIVED, "papers": []}
        if form["state"] == NOT_USED:
            return {"status": CLOSED, "papers": []}
        client = next((row for row in self.database.rows("clients") if row["client_id"] == form["client_id"]), None) if self._made_from(form) else None
        if not client:
            return {"status": BEING_CHECKED, "papers": []}
        seen = section.ask("clients", SERVICE)["clients"]
        found = next((row for row in seen if row["client_id"] == client["client_id"]), {})
        if client["status"] == possible.OPEN:
            return {"status": IS_OPEN, "papers": []}
        if client["status"] == possible.CLOSED:
            return {"status": CLOSED, "papers": []}
        here = {kind for kind, item in self._papers_of(one) if item["state"] in (WAITING, READING, READ, CHECK)}  # somebody or the AI still looks at it
        needed = [kind for kind in (PHOTO, ADDRESS) if kind not in here and any(line.startswith(f"{kind} of ") or line == kind for line in found.get("missing") or ())]
        return {"status": NEEDED if needed else BEING_CHECKED, "papers": needed}

    def wishes(self, client_id):
        """The newest first."""
        return self._all("portal_wishes", client_id)[::-1]

    def wishes_form(self, number):
        one = next((row for row in self._all("portal_wishes") if row["id"] == number), None)
        if not one:
            raise NotFound
        return one, saves.read(self.intake.folder / one["file"])

    def client_of(self, file):
        return next(row["client_id"] for row in self._all("portal_papers") if row["file"] == file)

    def readings(self, file):
        """Both readings of a paper that came from the portal, for the boxes of its form. The portal compares them (PQ57)."""
        one = next((row for row in self._all("portal_papers") if row["file"] == file), None)
        item = self.intake.get(one["added_id"]) if one and one["added_id"] else None
        if not one:
            raise NotFound
        if item and item["state"] in (WAITING, READING):
            return {"ready": False}
        reading = (item or {}).get("reading") or {}
        found = {value["key"]: value for value in reading.get("values", ()) if not value["person"] and value["value"] not in (None, "")} if (item or {}).get("state") != FAILED else {}

        def second(value):
            """In the CRM an empty second reading means "the same". The words of a PDF with real text were read only once."""
            return value["second"] if value["second"] is not None else value["value"] if reading.get("is_picture") else None
        return {"ready": True, "values": [{"key": key, "first": found[key]["value"], "second": second(found[key])} for key in READINGS if key in found]}

    # The CRM's own reader looks at every message

    def look_for_complaints(self):
        """The portal may have sorted a complaint as something else. When our reader hears one, a person answers "Is this a complaint?", as for every email."""
        for one in [row for row in self._all("portal_messages") if not row["looked"]]:
            item = self.intake.get(one["added_id"])
            try:
                self.reader.model.let_people_go_first() if hasattr(self.reader, "model") else None
                heard = self.reader.of_client(one["words"], HOW, item["reading"]["order"])
            except ModelStopped:
                return
            with self.database.change() as db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("UPDATE portal_messages SET looked = 1 WHERE item = ? AND looked = 0", (one["item"],)).rowcount or not heard.get("complaint_doubt"):
                    continue
                reading = item["reading"]
                reading["note"] |= {"complaint": True, "complaint_doubt": heard["complaint_doubt"]}
                db.execute("UPDATE added SET state = ?, reading = ?, failed = ? WHERE id = ?",
                           (CHECK, json.dumps(reading, ensure_ascii=False), json.dumps([say("is_this_a_complaint", words=heard["complaint_doubt"])], ensure_ascii=False), item["id"]))

    # A change that a client asked for

    def changes(self):
        """Those that wait for a person, the oldest first. differs: the client saw another value than the one that we hold. late: nobody answered for so long that a person may end it."""
        found = []
        for row in self._all("portal_changes"):
            if row["decision"]:
                continue
            held = self.saving.changes.held(row["client_id"], self._main(row["client_id"])["person_id"])[row["field"]]
            until = rules.add_working_days(rules.date.fromisoformat(row["asked_on"]), rule("days_portal_change"))
            paper = next((one["added_id"] for one in self._all("portal_papers", row["client_id"]) if one["file"] == row["paper"]), None)
            found.append(row | {"held": held, "differs": (row["old"] or None) != (held or None), "late": TODAY >= until, "added_id": paper})
        return found

    def decide(self, number, account, do, way):
        """Gives the problem in words, or nothing. The rules CHG-02 to CHG-04 hold here too, and a new phone number that nobody checked on the old one always needs the team leader."""
        one = next((row for row in self.changes() if row["id"] == number), None)
        if not one:
            raise AlreadyDone
        if do not in ("confirm", "no", "end") or do == "end" and not one["late"]:
            raise NotFound
        main = self._main(one["client_id"])
        if do == "confirm":
            problem = self.saving.change_by_hand(one["client_id"], main["person_id"], {one["field"]: one["new"]}, way, account, to_leader=one["field"] == "phone" and way != CALLED)
            if problem:
                return problem
        now = self._now()
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("UPDATE portal_changes SET decision = ?, who = ?, decided_at = ? WHERE id = ? AND decision IS NULL", ({"confirm": "Taken", "no": "Not used", "end": "Ended"}[do], account["person"], now, number)).rowcount:
                raise AlreadyDone
            if do == "end":
                words = say("portal_change_ended", what=KINDS[one["field"]].lower())
                db.execute("INSERT INTO outbox (sent_on, client_id, send_to, words, sent_by) VALUES (?, ?, ?, ?, ?)", (now, one["client_id"], main["address"], words, account["person"]))
                self.database.add_inside(db, "contacts", contact_id=self.database.next_id(db, "contacts", "H"), client_id=one["client_id"], date=TODAY.isoformat(), how="Letter", direction="To client",
                                         what_was_said=f"Letter to {main['address']}: {words}", reason="Change of details", written_by=account["person"])
            if do != "confirm":
                self.log.add(account, "Did not use a change from the portal" if do == "no" else "Ended a change from the portal", one["client_id"], KINDS[one["field"]], now, db)
        return None

    # Replies on the portal

    def item_of(self, contact):
        """The item of the portal behind this contact, or nothing."""
        return next((row["item"] for row in self._all("portal_messages", contact["client_id"]) if row["contact_id"] == contact["contact_id"]), None)

    def reply(self, client_id, words, answers, account, reason="Other"):
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            return self.reply_inside(db, client_id, words, answers, account, reason)

    def reply_inside(self, db, client_id, words, answers, account, reason):
        """An entry "for the client". The next file for the portal has it."""
        number = self.database.next_id(db, "contacts", "H")
        self.database.add_inside(db, "contacts", contact_id=number, client_id=client_id, date=TODAY.isoformat(), how=HOW, direction="To client", what_was_said=f"On the portal: {words}", for_client=words, reason=reason, written_by=account["person"])
        db.execute("INSERT INTO portal_replies VALUES (?, ?)", (number, answers))
        return number

    # Papers that a person asks for on the portal

    def ask_for(self, client_id, kind, account):
        """kind: a type of paper. Only a photo ID or a proof of address can be asked for there."""
        if kind not in (PHOTO, ADDRESS):
            raise NotFound
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO portal_asked (client_id, kind, day, papers) VALUES (?, ?, ?, ?)", (client_id, kind, TODAY.isoformat(), json.dumps([row["paper_id"] for row in self.database.rows("papers") if row["client_id"] == client_id])))
            self.saving.contacts.task(db, client_id, say("portal_paper_asked", paper=kind), account["person"], days.due(rule("days_reply")), f"Written by {account['name']}")
            self.log.add(account, "Asked for a paper on the portal", client_id, kind, self._now(), db)

    def papers_needed(self, client_id, people, rows):
        """A photo ID that has expired, and what a person asked for until such a paper is filed. Never a word about a request of the AML team, because the CRM does not hold one."""
        asks, found = self.database.fields.ask_on_portal, {}
        for person in people:
            ends = [row["expiry_date"] for row in rows if row["person_id"] == person["person_id"] and row["expiry_date"] and asks.get(row["type"]) == "yes" and group_of(row["type"]) == PHOTO]
            if ends and max(ends) < TODAY.isoformat():
                found[PHOTO] = min(found.get(PHOTO, max(ends)), max(ends))
        for one in self._all("portal_asked", client_id):
            before = json.loads(one["papers"])
            if one["kind"] not in found and not any(asks.get(row["type"]) == "yes" and group_of(row["type"]) == one["kind"] and row["paper_id"] not in before for row in rows):
                found[one["kind"]] = one["day"]
        return [{"kind": kind, "since": since} for kind, since in sorted(found.items())]

    # What goes to the portal

    def _main(self, client_id):
        """The linked person who is the main contact. For a joint client, a company or a trust there are more."""
        client = next(row for row in self.database.rows("clients") if row["client_id"] == client_id)
        people = [row for row in self.database.rows("people") if row["client_id"] == client_id]
        return next((row for row in people if row["full_name"] == client["main_contact"]), people[0] if people else {"person_id": None, "address": None, "address_changed_on": None, "date_of_birth": None, "full_name": client["client_name"]})

    def _complaints(self, client_id):
        """The newest step of each complaint that a client may read, and nothing before the acknowledgement."""
        steps = {}
        with self.database.change() as db:
            for row in db.execute("SELECT about, day, words FROM updates WHERE tool = ? AND client_id = ? ORDER BY number", (COMPLAINTS, client_id)):
                if row["words"] in STEPS:
                    steps.setdefault(row["about"], []).append({"number": row["about"], "day": row["day"], "update": row["words"]})
        return [listed[-1] for _, listed in sorted(steps.items()) if any(one["update"] == STEPS[0] for one in listed)]

    def _messages(self, client_id, contacts):
        """Only what the client wrote on the portal, and the field "for the client". Never what staff wrote about a contact."""
        names, answers = {row[1]: row[0] for row in self.staff_list}, {row["contact_id"]: row["answers"] for row in self._replies()}
        found = [{"number": row["contact_id"], "day": row["day"], "from": "client", "words": row["words"]} for row in self._all("portal_messages", client_id)]
        found += [{"number": row["contact_id"], "day": row["date"], "from": "us", "words": row["for_client"], "writer": names.get(row["written_by"]), "answers": answers.get(row["contact_id"])} for row in contacts if row["for_client"]]
        return sorted(found, key=lambda one: (one["day"], int(one["number"][1:])))

    def _replies(self):
        with self.database.change() as db:
            return [dict(row) for row in db.execute("SELECT * FROM portal_replies")]

    def write(self):
        """All files again, with the same time, also when nothing changed. So neither a file nor its time shows that something happened to one client."""
        if not self.out:
            return
        with self.one_at_a_time:
            place, at, door = self.out / "crm", self._now()[:16], []
            place.mkdir(parents=True, exist_ok=True)
            of = {part: {} for part in ("people", "contacts", "papers")}
            for part, listed in of.items():
                for row in self.database.rows(part):
                    listed.setdefault(row["client_id"], []).append(row)
            for client in self.database.rows("clients"):
                number, main = client["client_id"], self._main(client["client_id"])
                private = client["client_type"] in ("Individual", "Joint clients")
                door.append({"client": number, "date_of_birth": main["date_of_birth"], "phone": client["phone"], "phone_changed_on": client["phone_changed_on"],
                             "may_register": bool(private and client["status"] == possible.OPEN and main["date_of_birth"])})
                if possible.mark(client):  # there is no account yet, so there is nothing to show
                    continue
                holders = of["people"].get(number, []) if private else []
                whole = {"format": 1, "client": number, "made_at": at, "for": main["full_name"], "holders": [row["full_name"] for row in holders] or [client["client_name"]],
                         "contact": {"email": client["email"], "phone": client["phone"], "address": main["address"], "address_changed_on": main["address_changed_on"]},
                         "messages": self._messages(number, of["contacts"].get(number, [])), "papers_needed": self.papers_needed(number, holders, of["papers"].get(number, [])), "complaints": self._complaints(number)}
                _put(place / f"{number}.json", whole)
            _put(self.out / "door.json", door)


def _put(file, value):
    """Under another name first, which nobody can take for a finished file."""
    new = file.with_name(f"{file.name}.{secrets.token_hex(4)}.part")
    saves.write(new, json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8"))
    saves.rename(new, file)
