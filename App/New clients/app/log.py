"""The ordinary record: one entry for each step, message, view and choice. Only the Head of Compliance reads it.

An entry says who or what did it, when, for which application, and with which versions of the company documents. It never holds a name of a
client, a value, the words of a message or what somebody typed. Those stay where they belong, with their own access.

What could show that somebody was worried about a client is not here at all, and nothing says that it is missing. It stands in the reserved part (reserve.py).
"""
import json

from app import rules, settings
from app.chain import Chain

TOOL, NOBODY = "Onboarding tool", "Nobody was signed in"
THE_AML_TEAM, THE_CHECKS = "The AML team", "The checks"  # the first name stands only in the reserved part, and the second one in the ordinary record
RECORD = Chain("record", "at", "application", "client", "step", "who", "details", "documents")
make, first_changed = RECORD.make, RECORD.first_changed


def add(parts, db, step, who, application=None, details="", by=(), day_only=False):
    """db: the open change in which the step itself is saved. application: its row or its number.
    by: the names of the rules in rules.json that the step used. Their documents are entered with the version that the rules were made from."""
    number = application if isinstance(application, str) else application["application_id"] if application else ""
    client = db.execute("SELECT client_id FROM applications WHERE application_id = ?", [number]).fetchone()
    RECORD.add(db, at=parts.today().isoformat() if day_only else parts.moment(), application=number, client=client[0] if client else "", step=step, who=who, details=details,
               documents=json.dumps(_documents(by), sort_keys=True))


def _documents(names):
    known = rules.load()
    return {one["document"]: known["documents"][one["document"]] for name in names for one in known["rules"][name]["cites"] if one["document"] in known["documents"]}


def by_model():
    return f"AI model {settings.load()['model']}, checked by a second reading tool"


def entries(database):
    """The oldest first."""
    return [row | {"documents": json.loads(row["documents"])} for row in RECORD.entries(database)]
