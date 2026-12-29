"""The papers that people add. A file is kept, waits in line, and is read once, also when the app is closed in between."""
import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path

from app import copying, files, rules, saves, suspicion
from app.files import NotReadable
from app.model import ModelStopped
from app.second_reader import SecondReaderMissing
from app.texts import say

WAITING, READING, READ, FAILED = "Waiting", "Reading now", "Read", "Not read"
CHECK = "Please check"
INCOMING = "incoming"  # the name in "Added by" for a file that nobody added by hand
TRY_AGAIN = 60  # seconds, when the AI model or the second reader is not running


class AlreadyAdded(NotReadable):
    """item: the number of the file that we hold."""
    item = None


class Intake:
    def __init__(self, database, reader, folder):
        self.database, self.reader, self.folder = database, reader, Path(folder)
        self.something_new = threading.Event()
        self.reads_by_itself = False  # True once the line of the app is running
        self.after_reading = lambda number: None  # saving.py decides what happens with a paper that was read
        with database.change() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS added (id INTEGER PRIMARY KEY, name TEXT, file TEXT, print TEXT UNIQUE, who TEXT, added_at TEXT,
                state TEXT, reading TEXT, seconds REAL, problem TEXT, failed TEXT, client_id TEXT, save_id TEXT, original TEXT, came_with INTEGER, held TEXT)""")
            there = {row["name"] for row in db.execute("PRAGMA table_info(added)")}
            for column, kind in (("original", "TEXT"), ("came_with", "INTEGER"), ("held", "TEXT")):
                if column not in there:  # the file was made by an older version
                    db.execute(f"ALTER TABLE added ADD COLUMN {column} {kind}")
            db.execute("UPDATE added SET state = ? WHERE state = ?", (WAITING, READING))  # the app was closed while it read this one

    def add(self, name, data, who, when, date_in_words, original=None, came_with=None):
        """Keeps the file and puts it in line. A file that cannot be used is refused with a reason, and nothing is saved.
        original: "Yes" or "No", did a person say that the original came by post? Nothing when the way in is not known. A saved email is never an original.
        came_with: the number of the email that this file was attached to."""
        name = Path(name.replace("\\", "/")).name
        fingerprint = hashlib.sha256(data).hexdigest()
        with self.database.change() as db:
            before = db.execute("SELECT id, added_at, came_with FROM added WHERE print = ?", (fingerprint,)).fetchone()
        if before:
            problem = AlreadyAdded(say("already_added", date=date_in_words(before["added_at"][:10])))
            problem.item = before["id"] if before["came_with"] != came_with or came_with is None else None  # not when one email has the same file twice
            raise problem
        files.check(name, data)
        self.folder.mkdir(parents=True, exist_ok=True)
        file = f"{fingerprint[:24]}{files.kind_of(name)}"
        saves.write(self.folder / file, data)
        with self.database.change() as db:
            number = db.execute("INSERT INTO added (name, file, print, who, added_at, state, original, came_with) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (name, file, fingerprint, who, when, WAITING, "No" if files.kind_of(name) == ".eml" else original, came_with)).lastrowid
        if files.kind_of(name) == ".eml":
            self._add_attachments(data, number, who, when, date_in_words)
        self.something_new.set()
        return number

    def _add_attachments(self, data, number, who, when, date_in_words):
        """Each file in an email is a paper of its own, and never an original. It keeps the number of the email.
        A file that we held already keeps its first email, and this email keeps the number of that file."""
        held = []
        for name, content in files.attachments(data):
            try:
                self.add(name, content, who, when, date_in_words, "No", number)
            except NotReadable as problem:
                self.refuse(name, who, when, str(problem))
                if getattr(problem, "item", None) and problem.item not in held:
                    held.append(problem.item)
        if held:
            self.update(number, held=json.dumps(held))

    def files_held(self, number):
        """The papers that came again with this email, as their numbers. None for a file that waits for a person, or that is no paper."""
        held = json.loads(self.get(number)["held"] or "[]")
        papers = {row["_item"]: row["paper_id"] for row in self.database.rows("papers")}
        return [papers.get(one) for one in held]

    def refuse(self, name, who, when, problem):
        """A file that nobody handed in at the screen was refused. The list of added papers says why."""
        with self.database.change() as db:
            db.execute("INSERT INTO added (name, who, added_at, state, problem) VALUES (?, ?, ?, ?, ?)", (name, who, when, FAILED, problem))

    def note_print(self, text, page, day):
        """The same words for the same page on the same day are the same note."""
        return hashlib.sha256(json.dumps(["note", " ".join(text.lower().split()), page, day]).encode()).hexdigest()

    def has(self, fingerprint):
        with self.database.change() as db:
            return bool(db.execute("SELECT 1 FROM added WHERE print = ?", (fingerprint,)).fetchone())

    def add_note(self, reading, fingerprint, who, when):
        """A note that was read already. It has no file: its words are in the reading, as the person typed them."""
        try:
            with self.database.change() as db:
                return db.execute("INSERT INTO added (name, print, who, added_at, state, seconds, reading) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                  (f"Note by {who}", fingerprint, who, when, READ, reading["seconds"], json.dumps(reading, ensure_ascii=False))).lastrowid
        except sqlite3.IntegrityError as error:  # the same note was sent twice at the same moment
            raise AlreadyAdded(say("same_note")) from error

    def typed_note(self, reader, text, page, account, when, meeting=None):
        """A note that a person typed: the AI reads it, and it is saved or put in "Please check". Gives its number. reader: of notes.py. page: the client whose page is open, or nothing.
        Suspicion, AlreadyAdded and ModelStopped go on, and then nothing was kept."""
        suspicion.keep_out(text)
        fingerprint, start = self.note_print(text, page, f"Meeting on {meeting}" if meeting else rules.TODAY.isoformat()), time.monotonic()
        if self.has(fingerprint):
            raise AlreadyAdded(say("same_note"))
        with reader.model.a_person_waits():
            reading = reader.typed(text, page, account, meeting)
        if reading.pop("suspicion"):
            raise suspicion.Suspicion
        return self.keep_typed(reading, fingerprint, start, account, when)

    def keep_typed(self, reading, fingerprint, start, account, when):
        """A note or an order goes the same way: saved when every save check is true, and otherwise to "Please check"."""
        number = self.add_note(reading | {"seconds": round(time.monotonic() - start, 1)}, fingerprint, account["name"], when)
        self.finish(number)
        return number

    def get(self, number):
        with self.database.change() as db:
            row = db.execute("SELECT * FROM added WHERE id = ?", (number,)).fetchone()
        return self._as_item(row) if row else None

    def all(self):
        """The newest first."""
        with self.database.change() as db:
            return [self._as_item(row) for row in db.execute("SELECT * FROM added ORDER BY id DESC")]

    def _as_item(self, row):
        return dict(row) | {"reading": json.loads(row["reading"]) if row["reading"] else None, "failed": json.loads(row["failed"]) if row["failed"] else []}

    def place_of(self, file):
        """The file of a paper: one that was added here, or one of the papers that were there at the start."""
        added = self.folder / file
        return added if added.is_file() else copying.PAPERS / file

    def update(self, number, **values):
        with self.database.change() as db:
            db.execute(f"UPDATE added SET {', '.join(f'{key} = ?' for key in values)} WHERE id = ?", (*values.values(), number))

    def read_next(self):
        """Reads the file that waits longest. False when nothing waits. ModelStopped goes on, and then the file keeps waiting."""
        with self.database.change() as db:
            row = db.execute("SELECT * FROM added WHERE state = ? ORDER BY id LIMIT 1", (WAITING,)).fetchone()
            if not row:
                return False
            db.execute("UPDATE added SET state = ? WHERE id = ?", (READING, row["id"]))
        start = time.monotonic()
        try:
            self.reader.model.let_people_go_first()
            reading = self.reader.read(files.open_file(row["name"], saves.read(self.folder / row["file"])), files.kind_of(row["name"]) == ".eml")
        except (ModelStopped, SecondReaderMissing):
            self.update(row["id"], state=WAITING)
            raise
        except NotReadable as problem:
            self.update(row["id"], state=FAILED, problem=str(problem))
        except Exception as error:  # one broken file must not stop the line
            self.update(row["id"], state=FAILED, problem=say("nothing_read"))
            print(f"Paper {row['id']} was not read: {type(error).__name__}: {error}")
        else:
            reading.seconds = round(time.monotonic() - start, 1)
            self.update(row["id"], state=READ, seconds=reading.seconds, reading=json.dumps(asdict(reading), ensure_ascii=False))
            self.finish(row["id"])
        return True

    def finish(self, number):
        """Saves what was read, or puts it in "Please check"."""
        try:
            self.after_reading(number)
        except Exception as error:  # one paper that cannot be saved must not stop the line
            self.update(number, state=CHECK, failed=json.dumps([say("not_saved")]))
            print(f"Paper {number} was not saved: {type(error).__name__}: {error}")

    def work(self):
        """Runs as long as the app. One file at a time. A file that was read just before the app was closed is saved now."""
        for item in reversed(self.all()):
            if item["state"] == READ:
                self.finish(item["id"])
        while True:
            self.something_new.clear()
            try:
                while self.read_next():
                    pass
                self.something_new.wait()
            except (ModelStopped, SecondReaderMissing):
                self.something_new.wait(TRY_AGAIN)

    def start(self):
        self.reads_by_itself = True
        threading.Thread(target=self.work, daemon=True).start()
