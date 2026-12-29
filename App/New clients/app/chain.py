"""A list of entries in the tool's own file to which entries can only be added. Each one is linked to the one before it, so a change from outside is found.

The same way as in the AML agent, whose code was changed from src/kyc_assistant/agent/audit.py of the KYC assistant by 2ineddine, version e66f0b9:
https://github.com/2ineddine/kyc-document-agent

MIT License

Copyright (c) 2026 2ineddine

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
import hashlib
import json

FIRST = "0" * 64


class Chain:
    def __init__(self, table, *fields):
        """fields: the facts of an entry, in the order in which its code is made. All of them are texts."""
        self.table, self.fields = table, (*fields, "before")

    def make(self, database):
        """The table is not in fields.json, because no list, count or answer of the Ask box reads it."""
        name = self.table
        with database.change() as db:
            db.executescript(f"""
CREATE TABLE IF NOT EXISTS {name} (id INTEGER PRIMARY KEY AUTOINCREMENT, {", ".join(f"{field} TEXT NOT NULL" for field in self.fields)}, code TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS {name}_application ON {name} (application);
CREATE TRIGGER IF NOT EXISTS {name}_no_change BEFORE UPDATE ON {name} BEGIN SELECT RAISE(ABORT, 'an entry cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS {name}_no_delete BEFORE DELETE ON {name} BEGIN SELECT RAISE(ABORT, 'an entry cannot be deleted'); END;
""")

    def add(self, db, **facts):
        """db: the open change in which the step itself is saved, so there is no step without an entry."""
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")  # nobody else can add an entry between the last code and the new one
        last = db.execute(f"SELECT id, code FROM {self.table} ORDER BY id DESC LIMIT 1").fetchone()
        if last and self._last_number(db) < last["id"]:
            self._leave_a_gap(db, last["id"])
        entry = facts | {"before": last["code"] if last else FIRST}
        db.execute(f"INSERT INTO {self.table} ({', '.join(self.fields)}, code) VALUES ({', '.join('?' * len(self.fields))}, ?)", (*(entry[name] for name in self.fields), self._code(entry)))

    def _code(self, entry):
        return hashlib.sha256(json.dumps([entry[name] for name in self.fields], ensure_ascii=False).encode()).hexdigest()

    def _last_number(self, db):
        """The highest number that an entry ever had. SQLite remembers it in a table of its own, so entries that were deleted at the end leave a gap."""
        kept = db.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", [self.table]).fetchone()
        return kept[0] if kept else 0

    def _leave_a_gap(self, db, last):
        """Somebody took that number away. Without a gap, the next entry would hide what was deleted."""
        db.execute("DELETE FROM sqlite_sequence WHERE name = ?", [self.table])
        db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", [self.table, last + 1])

    def entries(self, database):
        """The oldest first."""
        with database.change() as db:
            return self.entries_in(db)

    def entries_in(self, db):
        """The same inside an open change."""
        return [dict(row) for row in db.execute(f"SELECT * FROM {self.table} ORDER BY id")]

    def first_changed(self, database):
        """The number of the first entry that was changed or deleted. None when the list is whole.

        One limit: who can write into the file with another program can delete entries at the end and also write the fitting last number beside the list, or delete the whole list with that number.
        Nothing on the same laptop shows that. It would need a copy of the last code in another place."""
        before, last = FIRST, 0
        with database.change() as db:
            for row in db.execute(f"SELECT * FROM {self.table} ORDER BY id"):
                if row["id"] != last + 1 or row["before"] != before or self._code(row) != row["code"]:
                    return row["id"] if row["id"] == last + 1 else last + 1
                before, last = row["code"], row["id"]
            return last + 1 if self._last_number(db) != last else None  # entries at the end were deleted
