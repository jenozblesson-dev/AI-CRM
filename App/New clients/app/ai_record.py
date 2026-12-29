"""What the AI did alone, and what it suggested: the two formats of the CRM, with 5 extra facts in each line.

One count runs through both lists. A line gets its number while it is saved, together with the work itself. So there is no work without
a line and no missing number. What may leave no trace, such as passing a paper to the AML team, never comes here at all.
"""
from datetime import datetime

from app import rules, settings

TOOL = "Onboarding"
MODEL, RULE, BOTH = "AI model", "Fixed rule", "Both"
OPENED = "Opened the account"
CLOSED, FIRST_REQUEST = "Closed the application", "Sent M1"
COUNTED = OPENED, CLOSED, FIRST_REQUEST  # each kind is counted on its own for the second checks
NEEDED, NOT_NEEDED = "Second check needed", "Not needed"
TAKEN, CHANGED, NOT_USED = "Taken", "Changed", "Not used"


def done_alone(parts, db, job, what, client_id, from_what, checks, made_by):
    """db: the open change in which the work itself is saved."""
    number = _next(db)
    parts.database.add_inside(db, "ai_saves", save_id=f"B{number:03d}", tool=TOOL, saved_on=parts.moment(), what_was_done=what, client_id=client_id, from_what=from_what,
                              checks_true=checks, second_check=_second_check(parts, db, what), undone="No", **_extra(number, job, made_by))


def _second_check(parts, db, what):
    """The first one, and then one in every few."""
    kind = next((one for one in COUNTED if what.startswith(one)), None)
    if not kind:
        return NOT_NEEDED
    [before] = db.execute("SELECT COUNT(*) FROM ai_saves WHERE what_was_done LIKE ? || '%'", [kind]).fetchone()
    return NOT_NEEDED if before % rules.value("second_check_every", parts.today()) else NEEDED


def suggested(parts, db, job, made_by, *, application, about, detail, words, group, source, decision, changed_to, who, opened=None, times=None):
    """opened: the time, in seconds, when this person last opened the item. times: for a decision in the CRM, when the item was opened and decided there."""
    opened_at, decided_at = times or (parts.moment(opened), parts.moment())
    seconds = (datetime.fromisoformat(decided_at) - datetime.fromisoformat(opened_at)).total_seconds() if times else parts.clock() - opened
    number = _next(db)
    parts.database.add_inside(db, "suggestions", suggestion_id=f"U{number:03d}", client_id=application["client_id"], application_id=application["application_id"], tool=TOOL,
                              suggested_on=decided_at, about=about, detail=detail, suggested=words, value_group=group,
                              from_words=source, decided=decision, changed_to=changed_to, decided_by=who, opened_at=opened_at, seconds=round(seconds),
                              **_extra(number, job, made_by))


def _next(db):
    return 1 + max(db.execute(f"SELECT COALESCE(MAX(line_number), 0) FROM {part}").fetchone()[0] for part in ("ai_saves", "suggestions"))


def _extra(number, job, made_by):
    return dict(line_number=number, job=job, made_by=made_by, model="none" if made_by == RULE else settings.load()["model"], rules_version=rules.version())
