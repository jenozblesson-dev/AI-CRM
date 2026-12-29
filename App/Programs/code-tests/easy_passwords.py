"""Makes the password of every made-up account the same as its sign-in name. The owner chose this on 25 December 2026, because this is a
test app on one laptop. Never do this in an app that real people use. The app itself has not changed: its own setup page still makes long random passwords.

Start it in the project folder: python code-tests/easy_passwords.py
Without accounts it creates them. With accounts it replaces only the passwords, and ends a lock after wrong tries.
"""
import secrets
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from app import accounts, main  # noqa: E402


def make_easy(parts):
    staff = parts.staff
    if not staff.are_set_up():
        staff.set_up(parts.staff_list)
    with closing(sqlite3.connect(staff.database)) as db, db:
        names = [row[0] for row in db.execute("SELECT name FROM accounts")]
        for name in names:
            salt = secrets.token_bytes(16)
            db.execute("UPDATE accounts SET salt = ?, password = ?, wrong = 0, locked_until = 0 WHERE name = ?", [salt, accounts._scramble(name, salt), name])
    return names


if __name__ == "__main__":
    print(f"{len(make_easy(main.everything(PROJECT / 'app-data')))} accounts now have their sign-in name as the password.")
