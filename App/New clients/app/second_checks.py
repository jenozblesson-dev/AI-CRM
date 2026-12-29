"""The first thing of each kind that the tool did alone, and then one in every few, is looked at by the Head of New Business."""
from datetime import date

from app import ai_record, dates, log, rules

RIGHT, WRONG = "Right", "Wrong"


class NotPossible(Exception):
    """The text says what to do."""


def waiting(parts):
    """The lines, the oldest first."""
    done = {row["line_number"] for row in parts.database.rows("second_checks")}
    return [row for row in parts.database.rows("ai_saves") if row["second_check"] == ai_record.NEEDED and row["line_number"] not in done]


def due(line):
    """The day until which it should be looked at."""
    day = date.fromisoformat(line["saved_on"].partition(" ")[0])
    return dates.add_working_days(day, rules.value("second_check_days", day))


def of_line(parts, number):
    return next((row for row in parts.database.rows("second_checks") if row["line_number"] == number), None)


def kinds(parts):
    return parts.database.fields.parts["second_checks"].fields["mistake"].choices


def save(parts, number, result, mistake, who):
    """There is no box for free text, because a text cannot be counted, and somebody could write a suspicion there."""
    if result not in (RIGHT, WRONG):
        raise NotPossible("Please choose Right or Wrong.")
    if result == WRONG and mistake not in kinds(parts):
        raise NotPossible("Please choose the kind of mistake.")
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        line = db.execute("SELECT second_check FROM ai_saves WHERE line_number = ?", [number]).fetchone()
        if not line or line["second_check"] != ai_record.NEEDED:
            raise NotPossible("This line needs no second check.")
        if db.execute("SELECT 1 FROM second_checks WHERE line_number = ?", [number]).fetchone():
            raise NotPossible("This was already done.")
        parts.database.add_inside(db, "second_checks", line_number=number, check_result=result, mistake=mistake if result == WRONG else None, checked_by=who, checked_on=parts.moment())
        log.add(parts, db, f"Second check of line {number}: {result}", who)
