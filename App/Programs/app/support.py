"""Support notes and permissions to speak. Both are prepared, and only Client Care decides (SUP-01 to SUP-04, document 14).

A prepared support note is worked out from the contacts each time, so an undone contact takes its suggestion with it.
"""
import re

from app.contacts import AlreadyDone
from app.gate import PREPARED_CHANGES
from app.intake import CHECK
from app.notes import EVENTS
from app.rules import TODAY, add_months, stamp, value as rule
from app.second import as_date
from app.texts import say

CLIENT_CARE = {"Client Care desk lead"}
# What a client asked for in a contact that the AI did not read, or where it saw nothing
PLAIN_REQUESTS = (("Letters in large print", re.compile(r"\blarge(r)? print\b", re.I)), ("Letters in braille", re.compile(r"\bbraille\b", re.I)))
DETAIL = "Support needed"


def decides(account):
    return account["job"] in CLIENT_CARE


def next_check(day):
    return add_months(day, rule("months_check_support_note")).isoformat()


class Support:
    def __init__(self, database, intake, saving):
        self.database, self.intake, self.saving, self.log = database, intake, saving, saving.log
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS support_decided (contact_id TEXT PRIMARY KEY)")

    def waiting(self, client=None):
        """The prepared support notes without a decision: [{contact_id, client_id, date, support, words, made_by}]"""
        with self.database.change() as db:
            decided = {row[0] for row in db.execute("SELECT contact_id FROM support_decided")}
        items = {item["id"]: ((item["reading"] or {}).get("note") or {}).get("support") for item in self.intake.all() if item["state"] != CHECK}  # before the click it is only a suggestion
        held = {(row["client_id"], row["support"].lower()) for row in self.database.rows("support_notes")}
        found = []
        for row in self.database.rows("contacts"):
            if row["contact_id"] in decided or client not in (None, row["client_id"]):
                continue
            by_ai = items.get(row["_item"])
            support = by_ai or (row["direction"] == "From client" and next((what for what, asked in PLAIN_REQUESTS if asked.search(row["what_was_said"] or "")), None))
            if support and (row["client_id"], support.lower()) not in held:
                found.append({key: row[key] for key in ("contact_id", "client_id", "date")} | {"support": support, "words": row["what_was_said"], "made_by": "AI model" if by_ai else "Fixed rule"})
        return found

    def find(self, contact):
        return next((one for one in self.waiting() if one["contact_id"] == contact), None)

    def problem(self, support, agreed, agreed_on):
        day = as_date(agreed_on)
        if not support.strip() or agreed != "yes" or not day or day > TODAY.isoformat():
            return say("support_incomplete")
        return say("support_only_what_we_do") if EVENTS.search(support) else None

    def confirm(self, one, support, agreed_on, account, seconds, now):
        """one: the prepared note, or only {"client_id"} for a note by hand."""
        support = " ".join(support.split())
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            if "contact_id" in one:
                same = support == one["support"]
                self._decide(db, one, "Taken" if same else "Changed", None if same else support, account, seconds)
            number = self.database.next_id(db, "support_notes", "S")
            self.database.add_inside(db, "support_notes", note_id=number, client_id=one["client_id"], support=support, agreed_on=as_date(agreed_on), next_check=next_check(TODAY))
            self.log.add(account, "Support note added", one["client_id"], f"{number}: {support}", now, db)

    def reject(self, one, account, seconds):
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            self._decide(db, one, "Not used", None, account, seconds)

    def _decide(self, db, one, decided, changed_to, account, seconds):
        """The first person who comes here decides."""
        if not db.execute("INSERT OR IGNORE INTO support_decided VALUES (?)", (one["contact_id"],)).rowcount:
            raise AlreadyDone
        self.saving.add_suggestions(db, one["client_id"], f"The contact {one['contact_id']}", [(DETAIL, one["support"], one["words"], decided, changed_to)], account, seconds, made_by=one["made_by"], job=PREPARED_CHANGES)

    def row(self, part, number):
        key = next(iter(self.database.fields.parts[part].fields))
        return next((row for row in self.database.rows(part) if row[key] == number), None)

    def checked(self, note, account, now):
        with self.database.change() as db:
            db.execute("UPDATE support_notes SET next_check = ? WHERE note_id = ?", (next_check(TODAY), note["note_id"]))
            self.log.add(account, "Support note checked", note["client_id"], f"{note['note_id']}, Date of the next check", now, db, note["next_check"], next_check(TODAY))

    def end(self, part, row, account, now):
        """The row leaves every list and answer. Nothing is deleted."""
        key = next(iter(self.database.fields.parts[part].fields))
        with self.database.change() as db:
            db.execute(f'UPDATE "{part}" SET _hidden = 1 WHERE "{key}" = ?', (row[key],))
            self.log.add(account, "Support note removed" if part == "support_notes" else "Permission to speak ended", row["client_id"], f"{row[key]}: {row.get('support') or row.get('person')}", now, db)
