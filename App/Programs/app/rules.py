"""Company rules that the CRM works with, and working days.

Every number of a rule is in rules.json: its values with their start dates, the day that decides, and the exact words of the document.
All code asks value() for it. A new value is added there and never replaces the old one, so an earlier case keeps its rule.
"""
import calendar
import json
from datetime import date, datetime, timedelta
from pathlib import Path

FILE = json.loads((Path(__file__).resolve().parent.parent / "rules.json").read_text(encoding="utf-8"))
RULES, VERSION = FILE["rules"], FILE["rules_version"]
TODAY = date(2027, 1, 4)


class NoRule(Exception):
    """No value is known for this day. The app then says "Rules need checking", and never goes on with an older value."""
    def __init__(self, name, day):
        super().__init__(f"{name} on {day}")
        self.rule, self.day = RULES[name]["what"], str(day or TODAY)[:10]


class NoHolidays(NoRule):
    """Nobody knows the bank holidays of this year yet. Only the date that needs them stays empty, and all other work goes on."""


def on_day(values, day=None):
    """The entry of a list with start dates that counted on a day. Without a day: today. Of two with the same start date, the one that was added later."""
    day = str(day or TODAY)[:10]
    return max((one for one in reversed(values) if one["from"] is None or one["from"] <= day), key=lambda one: one["from"] or "", default=None)


def value(name, day=None):
    """Which value of this rule counted on this day? "counts_by" in rules.json says which day decides."""
    entry = on_day(RULES[name]["values"], day)
    if entry is None or entry["value"] is None:
        raise NoRule(name, day)
    return entry["value"]


def source(name):
    document = RULES[name]["cites"][0]["document"]
    return f"document {document}, version {FILE['documents'][document]}"


def _holidays(day):
    """The bank holidays of the year of this day. None at all when nobody knows them yet."""
    entry = on_day(RULES["bank_holidays_england"]["values"], day)
    return [one for one in (entry and entry["value"]) or () if one[:4] == str(day.year)]


def is_working_day(day):
    holidays = _holidays(day)
    if not holidays:
        raise NoHolidays("bank_holidays_england", day)
    return day.weekday() < 5 and day.isoformat() not in holidays


def add_months(day, count):
    """The same day, a number of months later or earlier. The 29th of February becomes the 28th."""
    years, month = divmod(day.month - 1 + count, len(calendar.month_name) - 1)
    year, month = day.year + years, month + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def days_before(count):
    """The day a number of days ago."""
    return (TODAY - timedelta(count)).isoformat()


def holidays_end():
    """The last day for which we know if it is a bank holiday. Worked out from all entries, up to the first year that is missing."""
    last = min(date(int(day[:4]), 12, 31) for entry in RULES["bank_holidays_england"]["values"] for day in entry["value"] or ())
    while _holidays(following := last.replace(year=last.year + 1)):
        last = following
    return last


def holidays_end_soon():
    return TODAY >= add_months(holidays_end(), -value("holidays_told_before"))


def working_days_used(start, end):
    """The first day is day 0, so from Wednesday to Friday are 2. The same as in the complaints agent."""
    return sum(is_working_day(start + timedelta(n)) for n in range(1, (end - start).days + 1))


def add_working_days(day, count):
    """The day a number of working days later. The first day is day 0, even on a weekend."""
    while count:
        day += timedelta(1)
        count -= is_working_day(day)
    return day


def stamp(seconds):
    """The company's day, with the real time of the day: 2027-01-04T09:14:00."""
    return f"{TODAY.isoformat()}T{datetime.fromtimestamp(seconds):%H:%M:%S}"
