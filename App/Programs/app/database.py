"""The CRM's own file. Its tables are made from fields.json, so a field that is not in that list has no place to go."""
import sqlite3
from contextlib import closing, contextmanager

NUMBERS = {"number", "money"}


class Database:
    def __init__(self, file, fields):
        self.file = file
        self.fields = fields
        with self.change() as db:
            for part in fields.parts.values():
                columns = [f'"{f.key}" {"NUMERIC" if f.kind in NUMBERS else "TEXT"}' for f in part.fields.values()]
                db.execute(f'CREATE TABLE IF NOT EXISTS "{part.key}" (row INTEGER PRIMARY KEY, _hidden INTEGER, _item INTEGER, {", ".join(columns)})')
                there = {row["name"] for row in db.execute(f'PRAGMA table_info("{part.key}")')}
                for f, column in [("_hidden", "_hidden INTEGER"), ("_item", "_item INTEGER"), *zip(part.fields, columns)]:
                    if f not in there:  # a field that was added to fields.json after this file was made
                        db.execute(f'ALTER TABLE "{part.key}" ADD COLUMN {column}')

    @contextmanager
    def change(self):
        """Everything inside is saved together, or nothing is."""
        with closing(sqlite3.connect(self.file, timeout=30)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def add(self, part, **details):
        with self.change() as db:
            self.add_inside(db, part, **details)

    def add_inside(self, db, part, of_item=None, **details):
        """of_item: the number of the paper behind this row, so that all rows of one paper can be undone together."""
        self.fields.check(part, details)
        details = details | {"_item": of_item}
        names = ", ".join(f'"{name}"' for name in details)
        db.execute(f'INSERT INTO "{part}" ({names}) VALUES ({", ".join("?" * len(details))})', list(details.values()))

    def next_id(self, db, part, letters, first=1):
        """The next free number, such as FW3001 or D3002. A row that was undone keeps its number."""
        key = next(iter(self.fields.parts[part].fields))
        used = [int(row[0][len(letters):]) for row in db.execute(f'SELECT "{key}" FROM "{part}" WHERE "{key}" LIKE ?', (letters + "%",)) if row[0][len(letters):].isdigit()]
        return f"{letters}{max([number for number in used if number >= first], default=first - 1) + 1:03}"

    def rows(self, part):
        """All rows, without those that were undone."""
        self.fields.check(part, ())
        with self.change() as db:
            return [dict(row) for row in db.execute(f'SELECT * FROM "{part}" WHERE _hidden IS NULL ORDER BY row')]
