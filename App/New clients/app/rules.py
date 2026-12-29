"""The company rules, from rules.json. No other file holds a company number.

A rule is a list of values, each with its first day, and it names the day that decides. A new value is added and never takes the place of
an old one, so an application keeps the value that counted on its own day.
"""
import json
from datetime import date
from pathlib import Path

from app import pages

FILE = Path(__file__).resolve().parent.parent / "rules.json"
TAX_YEAR_STARTS = "{}-04-06"  # by law
DAYS = {"received": "the day on which the application came in", "form_year": "the tax year on the form", "check_year": "the tax year of the day of the check",
        "check": "the day of the check", "last_request": "the day of the last request", "closing": "the day of the closing", "complete": "the day on which it was complete",
        "question": "the day on which the question came", "opening": "the day of the opening", "done": "the day on which it was done", "today": "today", "shown": "the day on which the line is shown",
        "counted": "the year of the day that is counted"}


class NoRule(Exception):
    """No value counts on this day yet, such as for a new tax year. The last value is never used in its place."""

    def __init__(self, what, when):
        super().__init__(f"{what}: no value for {when}")
        self.what, self.when = what, when


def load():
    return json.loads(FILE.read_text(encoding="utf-8"))


def version():
    """As it stands in each line about the work of the AI."""
    return f"onboarding-{load()['rules_version']}"


def value(name, day):
    """Which value counted on this day?"""
    rule = load()["rules"][name]
    first = ONLY_ITS_YEAR.get(rule["counts_by"])
    earliest = first(day).isoformat() if first else ""
    fits = [one for one in rule["values"] if earliest <= (one["from"] or "") <= day.isoformat()]
    chosen = sorted(fits, key=lambda one: one["from"] or "")[-1:]  # of two with the same first day, the one that was added later
    if not chosen or chosen[0]["value"] is None:  # an empty value means "not known yet"
        raise NoRule(rule["what"], f"the tax year {tax_year(day)}" if first is tax_year_start else pages.day(day.isoformat()))
    return chosen[0]["value"]


def last_year(name):
    """The last year for which a list of days is known."""
    return max(date.fromisoformat(one["from"]).year for one in load()["rules"][name]["values"] if one["value"] is not None)


def first_day_without_numbers():
    """The first day of the tax year for which a number is missing."""
    of_a_year = [rule for rule in load()["rules"].values() if rule["counts_by"] in OF_A_TAX_YEAR]
    last = min(max(tax_year_start(date.fromisoformat(one["from"])) for one in rule["values"] if one["value"] is not None) for rule in of_a_year)
    return date.fromisoformat(TAX_YEAR_STARTS.format(last.year + 1))


def document(name):
    """The number of the company document that a rule comes from."""
    return load()["rules"][name]["cites"][0]["document"]


class Case:
    """The rules for one application: each rule is looked up on the day that it names itself."""

    def __init__(self, **days):
        self.days = {DAYS[name]: day for name, day in days.items()}

    def __getitem__(self, name):
        return value(name, self.days[load()["rules"][name]["counts_by"]])


def tax_year_in(words):
    """The first day of a tax year that is written as "2026 to 2027"."""
    return date.fromisoformat(TAX_YEAR_STARTS.format(words[:4]))


def tax_year_start(day):
    this_year, last_year = (date.fromisoformat(TAX_YEAR_STARTS.format(year)) for year in (day.year, day.year - 1))
    return this_year if day >= this_year else last_year


def tax_year(day):
    """2026 to 2027"""
    start = tax_year_start(day).year
    return f"{start} to {start + 1}"


OF_A_TAX_YEAR = DAYS["form_year"], DAYS["check_year"]
ONLY_ITS_YEAR = dict.fromkeys(OF_A_TAX_YEAR, tax_year_start) | {DAYS["counted"]: lambda day: date(day.year, 1, 1)}  # such a value says nothing about the next year
