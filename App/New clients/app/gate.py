"""The one place that is asked before the tool does something alone: "May this job work alone now?"

No other part of the code looks at a switch. Later this place also reads the orders of the AI control centre, and nothing else changes.
"""
import logging
import sqlite3

from app import log

MESSAGES, OPENING, UNUSUAL, READING = "ONB-1", "ONB-2", "ONB-3", "ONB-4"
SWITCH = {MESSAGES: "Automatic messages and closing", OPENING: "Automatic opening"}
# ONB-4 has no switch. The building project says here whether it may work alone. What looks unusual is always for a person, so it is in neither list
ALONE = {READING: True}


def may_work_alone(parts, job):
    """When a switch cannot be read, the answer is no."""
    if job in ALONE:
        return ALONE[job]
    if job not in SWITCH:
        return False
    return is_on(parts, job)


def is_on(parts, job):
    try:
        uses = [row["put"] for row in uses_of(parts, job)]
    except sqlite3.Error:
        logging.exception("The switches cannot be read, so nothing is done alone.")
        return False
    return not uses or uses[-1] == "On"  # both switches are on at the start


def uses_of(parts, job):
    return [row for row in parts.database.rows("switch_uses") if row["switch"] == SWITCH[job]]


class ReasonNeeded(Exception):
    pass


def reasons(parts):
    return parts.database.fields.parts["switch_uses"].fields["reason"].choices


def use_switch(parts, job, put, who, reason=None):
    """Off at any time. On again only with one of the reasons."""
    if is_on(parts, job) == (put == "On"):
        return  # nothing changes
    if put == "On" and reason not in reasons(parts):
        raise ReasonNeeded
    with parts.database.change() as db:
        parts.database.add_inside(db, "switch_uses", switch=SWITCH[job], put=put, used_by=who, used_at=parts.moment(), reason=reason if put == "On" else None)
        log.add(parts, db, f"Switched {put.lower()}: {SWITCH[job]}", who)
