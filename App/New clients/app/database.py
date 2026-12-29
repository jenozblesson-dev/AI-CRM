"""This tool's own file, with the same code as the CRM. Its tables are made from fields.json, so a field that is not in that list has no place to go."""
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
                db.execute(f'CREATE TABLE IF NOT EXISTS "{part.key}" (row INTEGER PRIMARY KEY, {", ".join(columns)})')
                there = {row["name"] for row in db.execute(f'PRAGMA table_info("{part.key}")')}
                for f, column in zip(part.fields.values(), columns):
                    if f.key not in there:  # the list has grown since this file was made
                        db.execute(f'ALTER TABLE "{part.key}" ADD COLUMN {column}')

    @contextmanager
    def change(self):
        """Everything inside is saved together, or nothing is."""
        with closing(sqlite3.connect(self.file, timeout=30)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete = ON")  # what is deleted is also gone from the file
            yield db

    def add(self, part, **details):
        with self.change() as db:
            self.add_inside(db, part, **details)

    def add_inside(self, db, part, **details):
        self.fields.check(part, details)
        names = ", ".join(f'"{name}"' for name in details)
        db.execute(f'INSERT INTO "{part}" ({names}) VALUES ({", ".join("?" * len(details))})', list(details.values()))

    def rows(self, part):
        self.fields.check(part, ())
        with self.change() as db:
            return [dict(row) for row in db.execute(f'SELECT * FROM "{part}" ORDER BY row')]
