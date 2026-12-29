"""The record: who asked, opened or changed what, and when. Nothing here can be changed or deleted by the app.

Each entry gets a code, worked out from its own words and from the code of the entry before it, as in Projects 2 and 3. So when somebody
changes, adds or deletes an entry in the file itself, the codes no longer fit, and the Record page says where that starts. This shows a
change, but it cannot stop one. A person who knows this program could also work out every code again.
A limit: the number of entries and the last code (log_end) stand in the same file. Somebody who deletes the last entries and also puts both of these back
to the entry before them leaves a record that looks complete, only shorter. Nothing in this app can show that. A copy of the file kept somewhere else would.
"""
import hashlib
import json

FIELDS = ("id", "happened_at", "who", "what", "client_id", "details", "old", "new", "groups")
THE_AI = {"person": "The AI, alone"}
AML = "G"


class Log:
    def __init__(self, database):
        self.database = database
        with database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, happened_at TEXT, who TEXT, what TEXT, client_id TEXT, details TEXT, old TEXT, new TEXT, groups TEXT, code TEXT)")
            # How many entries there are, and the last code. Without this, nobody would see that the last entries are gone
            db.execute("CREATE TABLE IF NOT EXISTS log_end (id INTEGER PRIMARY KEY CHECK (id = 1), entries INTEGER, code TEXT)")
            db.execute("INSERT OR IGNORE INTO log_end VALUES (1, 0, '')")
            for change in ("UPDATE", "DELETE"):
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS log_no_{change.lower()} BEFORE {change} ON log
                               BEGIN SELECT RAISE(ABORT, 'An entry in the record cannot be changed or deleted'); END""")

    def add(self, account, what, client_id, details, now, db=None, old=None, new=None, groups=""):
        """db: a running save, so that the entry is kept only together with it. groups: the letters of section 5 that a reader needs for the details, such as F."""
        if db is None:
            with self.database.change() as own:
                return self.add(account, what, client_id, details, now, own, old, new, groups)
        db.execute("INSERT OR IGNORE INTO log_end VALUES (1, 0, '')")  # somebody deleted it. The entry is still written, and its code will not fit the one before it
        # First, so that nobody else can write until this entry is saved. A number that was used is never given again, so a gap stays
        db.execute("UPDATE log_end SET entries = MAX(entries, (SELECT COALESCE(MAX(id), 0) FROM log)) + 1")
        number, before = db.execute("SELECT entries, code FROM log_end").fetchone()
        entry = dict(zip(FIELDS, (number, now, account["person"], what, client_id, details, *(None if value is None else str(value) for value in (old, new)), groups)))
        code = _code(before, entry)
        db.execute(f"INSERT INTO log ({', '.join(FIELDS)}, code) VALUES ({', '.join('?' * len(FIELDS))}, ?)", [*entry.values(), code])
        db.execute("UPDATE log_end SET code = ?", (code,))

    def all(self):
        with self.database.change() as db:
            return [dict(row) for row in db.execute("SELECT * FROM log ORDER BY id")]

    def first_change(self):
        """The number of the first entry that was changed, added or deleted outside the app, or nothing."""
        with self.database.change() as db:
            rows, end = [dict(row) for row in db.execute("SELECT * FROM log ORDER BY id")], db.execute("SELECT entries, code FROM log_end").fetchone()
        code = ""
        for number, entry in enumerate(rows, 1):
            code = _code(code, entry)
            if entry["id"] != number or entry["code"] != code:
                return number
        if not end or len(rows) < end["entries"]:
            return len(rows) + 1
        return len(rows) if len(rows) > end["entries"] or code != end["code"] else None


def _code(before, entry):
    return hashlib.sha256(json.dumps([before, *(entry[field] for field in FIELDS)], ensure_ascii=False).encode()).hexdigest()
