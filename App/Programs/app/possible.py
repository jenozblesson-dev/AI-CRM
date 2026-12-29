"""A possible client: somebody whose account is not open yet, or whose application was closed. 

Records and the link use it, so the hiding happens in the search itself, before any page, count, spreadsheet or answer.
"""
import json

from app.texts import say

OPEN, NOT_OPEN_YET, CLOSED = "Open", "Not open yet", "Application closed"
POSSIBLE = (NOT_OPEN_YET, CLOSED)
HEAD = "Head of New Business"  # confirms a second change of contact details while the account is not open
WRITTEN = ("Email", "Letter", "Secure message")
# What others see. A list that is not here is left out as a whole
SHOWN = {"clients": {"client_id", "client_name", "status", "main_contact", "email", "email_changed_on", "phone", "phone_changed_on", "prefers"},
         "people": {"person_id", "client_id", "full_name", "address", "address_changed_on"}, "contacts": None, "tasks": None, "changes": None, "support_notes": None, "permissions": None, "address_changes": None}
WORDS = {"contacts": ("what_was_said", "reason", "for_client"), "tasks": ("what", "came_from")}


class NotShown(str):
    """Stands in the place of a detail that this person may not see. No condition fits it, and no total counts it."""


def mark(client):
    """The words beside the name of a possible client. Nothing for a client."""
    return {NOT_OPEN_YET: say("possible_client"), CLOSED: CLOSED}.get(client["status"], "")


def numbers(db):
    """The client numbers of all possible clients."""
    return {row[0] for row in db.execute("SELECT client_id FROM clients WHERE status IN (?, ?)", POSSIBLE)}


def danger(db, item):
    """Does the file or note say that somebody may be in danger?"""
    found = db.execute("SELECT reading FROM added WHERE id = ?", (item,)).fetchone() if item is not None else None
    return bool(found and ((json.loads(found[0] or "null") or {}).get("note") or {}).get("danger"))


class View:
    """What one person sees of the possible clients, for one search."""
    def __init__(self, db, access, new_business):
        """new_business: the names of the people in New Business, whose entries and tasks are about the application."""
        self.access, self.new_business, self.db = access, {*new_business, "New Business"}, db
        self.clients = set() if access.possible == "all" else numbers(db)

    def of(self, part, row, item):
        """The row as this person may see it, or nothing. item: the number of the file or note behind it."""
        if row.get("client_id") not in self.clients:
            return row
        if self.access.possible != "little" or part not in SHOWN:
            return None
        if part == "clients" or part == "people":
            return {key: value if key in SHOWN[part] or value is None and key == "looked_after_by" else NotShown(say("possible_field")) for key, value in row.items()}
        if part == "tasks" and row["owner"] in self.new_business:
            return None
        if part == "changes" and row["paper_id"]:
            row = row | {"paper_id": None}
        if part in WORDS and self._own_words(part, row, item) and not (self.access.leads and danger(self.db, item)):
            return row | {key: NotShown(say("possible_words")) if key == WORDS[part][0] else NotShown(say("possible_field")) if row[key] else None for key in WORDS[part]}
        return row

    def _own_words(self, part, row, item):
        """The client wrote it, or New Business wrote it about the application. A call that Customer Services wrote down is open to them."""
        if part == "contacts":
            if row["written_by"] in self.new_business:
                return True
            return row["direction"] != "To client" and (row["how"] in WRITTEN or not row["how"] and self._from_a_file(item))
        return item is not None and any(self._own_words("contacts", dict(one), item) for one in self.db.execute("SELECT direction, how, written_by FROM contacts WHERE _item = ?", (item,)))

    def _from_a_file(self, item):
        """An entry that nobody confirmed yet has no "How". A typed note has no file, and an email or letter has one."""
        found = self.db.execute("SELECT file FROM added WHERE id = ?", (item,)).fetchone() if item is not None else None
        return bool(found and found[0])
