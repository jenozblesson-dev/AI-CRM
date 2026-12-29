"""Facts that nobody stores, because ordinary code works them out each time: a person's age, or if a withdrawal is late.

A question can use them like any other field. Each belongs to the same group of section 5 as the part it is in.
"""
from datetime import date

from app import days
from app.fields import Field
from app.possible import NotShown
from app.rules import TODAY, NoHolidays, holidays_end, value, working_days_used

YES_NO = ("Yes", "No")
NOT_KNOWN = "why_not_known"  # beside the worked out facts of a row: why one of them is empty
DAYS_FOR = {"Stocks and Shares ISA": "days_isa", "Investment Account": "days_investment_account", "Personal Pension": "days_pension"}  # the rule for a withdrawal


def _date(text):
    return date.fromisoformat(text) if text else None


def _yes(fact):
    return "Yes" if fact else "No"


def _withdrawal(row):
    if row["status"] == "On hold":  # no day is counted, and the reason is not shown
        return {}
    asked = row["date_asked"]
    allowed = value(DAYS_FOR[row["product"]], asked)
    if row["same_day"] == "Yes":
        allowed = 0 if (row["time_approved"] or "99") < value("same_day_approved_before", asked) else 1
    elif "New bank account" in (row["note"] or ""):
        allowed += value("extra_days_new_bank_account", asked)
    return _timed(row["date_asked"], row["date_paid"], allowed)


def _timed(start, end, allowed):
    start, end = _date(start), _date(end) or TODAY
    try:
        used = working_days_used(start, end)
    except NoHolidays as error:  # what is late already on the last day that we know is surely late
        try:
            late = working_days_used(start, min(end, holidays_end())) > allowed
        except NoHolidays:  # it began before the first year of the list
            late = False
        return {"days_allowed": allowed, "late": "Yes" if late else None, NOT_KNOWN: days.not_known(error)}
    return {"working_days": used, "days_allowed": allowed, "late": _yes(used > allowed)}


def _age(row):
    if isinstance(row["date_of_birth"], NotShown):  # of a possible client: the age would tell it too
        return {"age": row["date_of_birth"]}
    born = _date(row["date_of_birth"])
    return {"age": TODAY.year - born.year - ((TODAY.month, TODAY.day) < (born.month, born.day))} if born else {}


def _field(key, name, words, kind, group, choices=()):
    return Field(key, name, tuple(words), kind, group, "", tuple(choices))


def _times(group):
    return [_field("working_days", "Working days taken", ["how long it took", "how long it has waited", "duration"], "number", group),
            _field("days_allowed", "Working days allowed", ["service standard", "time limit"], "number", group),
            _field("late", "Later than allowed?", ["late", "overdue", "too slow", "past its deadline", "in time"], "choice", group, YES_NO)]


FIELDS = {part: {f.key: f for f in listed} for part, listed in {
    "people": [_field("age", "Age", ["how old", "years old", "adult", "child"], "number", "A")],
    "contacts": [_field("waiting", "Still waiting for a call back?", ["nobody called back", "promised call not made", "call back missed"], "choice", "B", YES_NO)],
    "withdrawals": _times("D"), "transfers": _times("D"), "address_changes": _times("A"),
    "papers": [_field("expired", "Expired?", ["out of date", "run out", "still valid"], "choice", "E", YES_NO)],
}.items()}

WORK_OUT = {
    "people": _age,
    "contacts": lambda row: {"waiting": _yes(row["call_back_promised_for"] and not row["call_back_made_on"])},
    "withdrawals": _withdrawal,
    "transfers": lambda row: _timed(row["papers_received"], row["date_finished"], value("days_transfer", row["papers_received"])),
    "address_changes": lambda row: _timed(row["date_asked"], row["date_changed"], value("days_address_change", row["date_asked"])),
    "papers": lambda row: {"expired": _yes(row["expiry_date"] < TODAY.isoformat())} if row["expiry_date"] else {},
}


def add(part, row):
    """The row with its worked out facts. One that cannot be worked out is empty."""
    return row | dict.fromkeys(FIELDS.get(part, {})) | (WORK_OUT[part](row) if part in WORK_OUT else {})
