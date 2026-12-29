"""Staff accounts: who can sign in. The same code as in Projects 1 and 3, with one list for the whole company.

A password is stored only in a scrambled form (scrypt with a random salt) that cannot be turned back.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from contextlib import closing

import openpyxl

from app.rules import value
from app.texts import say

LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # without letters and numbers that look alike


class AlreadySetUp(Exception):
    pass


class NotAdded(Exception):
    """The text says why an account was not added."""


def _scramble(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1)


def _new_password():
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(4))


def staff_list(file):
    """Everyone in the company's list: sign-in name, name, job, team, and if the account is active or closed."""
    book = openpyxl.load_workbook(file, read_only=True, data_only=True)
    rows = [row[:5] for row in book["Staff"].iter_rows(min_row=2, values_only=True) if row[0]]
    book.close()
    return rows


class Accounts:
    def __init__(self, database, clock=time.time):
        self.database = database
        self.clock = clock
        with closing(self._open()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS accounts (
                name TEXT PRIMARY KEY, person TEXT, job TEXT, team TEXT, status TEXT, salt BLOB, password BLOB,
                wrong INTEGER DEFAULT 0, locked_until REAL DEFAULT 0)""")

    def _open(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def are_set_up(self):
        with closing(self._open()) as db:
            return db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] > 0

    def set_up(self, staff):
        """Creates the accounts in the list. Gives the new passwords, which cannot be shown again."""
        passwords, rows = {}, []
        for name, person, job, team, status in staff:
            salt = secrets.token_bytes(16)
            passwords[name] = _new_password()
            rows.append((name, person, job, team, status, salt, _scramble(passwords[name], salt)))
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]:
                raise AlreadySetUp
            db.executemany("INSERT INTO accounts (name, person, job, team, status, salt, password)"
                           " VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        return passwords

    def get(self, name):
        """The account as it is now, or None when it is closed or unknown."""
        with closing(self._open()) as db:
            row = db.execute("SELECT name, person, job, team FROM accounts WHERE name = ? AND status = 'Active'",
                             [name]).fetchone()
        return dict(row) if row else None

    def sign_in(self, name, password):
        """Gives the account, or None. The reason is not given, so nobody can find out which names exist."""
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM accounts WHERE name = ?", [name]).fetchone()
            scrambled = _scramble(password, row["salt"] if row else b"no such account.")
            if not row or row["locked_until"] > self.clock():
                return None
            if not hmac.compare_digest(scrambled, row["password"]):
                wrong = row["wrong"] + 1
                locked = self.clock() + value("locked_minutes") * 60 if wrong >= value("wrong_passwords") else 0
                db.execute("UPDATE accounts SET wrong = ?, locked_until = ? WHERE name = ?",
                           [0 if locked else wrong, locked, name])
                return None
            db.execute("UPDATE accounts SET wrong = 0, locked_until = 0 WHERE name = ?", [name])
        return self.get(name)

    # For the Admin

    def all(self):
        """Every account, also the locked and closed ones, without the scrambled passwords. locked_out: after wrong passwords, for a short time."""
        with closing(self._open()) as db:
            return [dict(row) | {"locked_out": row["locked_until"] > self.clock()} for row in db.execute("SELECT name, person, job, team, status, locked_until FROM accounts ORDER BY rowid")]

    def add(self, name, person, job, team):
        """Gives the new password, which cannot be shown again."""
        name, person = name.strip(), " ".join(person.split())
        if not all((name, person, job, team)):
            raise NotAdded(say("account_incomplete"))
        if not re.fullmatch("[a-z0-9]+", name):
            raise NotAdded(say("account_name_letters"))
        salt, password = secrets.token_bytes(16), _new_password()
        try:
            with closing(self._open()) as db, db:
                db.execute("INSERT INTO accounts (name, person, job, team, status, salt, password) VALUES (?, ?, ?, ?, 'Active', ?, ?)", [name, person, job, team, salt, _scramble(password, salt)])
        except sqlite3.IntegrityError as error:
            raise NotAdded(say("account_name_used")) from error
        return password

    def new_password(self, name):
        """Replaces the password, and ends a lock after wrong ones."""
        salt, password = secrets.token_bytes(16), _new_password()
        with closing(self._open()) as db, db:
            db.execute("UPDATE accounts SET salt = ?, password = ?, wrong = 0, locked_until = 0 WHERE name = ?", [salt, _scramble(password, salt), name])
        return password

    def unlock(self, name):
        with closing(self._open()) as db, db:
            db.execute("UPDATE accounts SET wrong = 0, locked_until = 0 WHERE name = ?", [name])

    def change(self, name, job=None, team=None, status=None):
        with closing(self._open()) as db, db:
            db.execute("UPDATE accounts SET job = COALESCE(?, job), team = COALESCE(?, team), status = COALESCE(?, status) WHERE name = ?", [job, team, status, name])

    def as_list(self):
        """The same form as staff_list, with the accounts as they are now."""
        return [tuple(row[key] for key in ("name", "person", "job", "team", "status")) for row in self.all()]
