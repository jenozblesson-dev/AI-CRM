"""Turns the words of a note, such as "tmrw" or "weds", into a date. When the words can be read in two ways, it gives none, and a person chooses."""
import re
from datetime import date, timedelta

from app import rules
from app.pages import day as in_words
from app.rules import NoHolidays, add_working_days
from app.second import as_date
from app.texts import say

WEEK = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAY = r"\b(mon|tue|wed|thu|fri|sat|sun)(?:s|rs|r|day|sday|nesday|rsday|urday)?\b"
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTH = r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"
TOMORROW = r"\b(tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr|tmw|tmoro|2moro|tomoz)\b"
TODAY = r"\b(today|tdy|tonight|this (morning|afternoon|evening)|eod|end of (the )?day|later on)\b"
FULL_MONTHS = "january february march april may june july august september october november december".split()
# Every way in which a note names a time. "may" and "mar" alone are other words too, so these two need a number beside them
NAMED = re.compile("|".join((WEEKDAY, TOMORROW, TODAY, r"\b(?:\d{1,2}(?:st|nd|rd|th)? )?(?:" + "|".join(name for name in [*FULL_MONTHS, *MONTHS] if name not in ("may", "mar")) + r")\b(?: \d{1,2}(?:st|nd|rd|th)?\b)?",
                            r"\b\d{1,2}(?:st|nd|rd|th)? (?:may|mar)\b", r"\b(?:may|mar) \d{1,2}(?:st|nd|rd|th)?\b", r"\b\d{1,2}(?:st|nd|rd|th)\b",
                            r"\b(?:next|this|end of the|end of) (?:week|month|year)\b", r"\b(?:in|within) (?:\d+|a|an|one|two|three|four|five|six|seven|ten) (?:working )?(?:day|week|month)s?\b")), re.I)
SMALL = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}


def named(text):
    """The words of a text that name a time, as they stand there: "tmrw", "fri", "15 jan" or "next week"."""
    return list(dict.fromkeys(found[0] for found in NAMED.finditer(" ".join(text.split()))))


def named_together(text):
    """The same, but words for one time that stand side by side are one: "fri 8th"."""
    text, found = " ".join(text.split()), []
    for one in NAMED.finditer(text):
        if found and re.fullmatch(r",? ?(the )?", text[found[-1][1]:one.start()]):
            found[-1][1] = one.end()
        else:
            found.append([one.start(), one.end()])
    return list(dict.fromkeys(text[start:end] for start, end in found))


def due(count):
    """The day that lies this number of working days after today, or nothing past the end of the list of bank holidays."""
    try:
        return add_working_days(rules.TODAY, count).isoformat()
    except NoHolidays:
        return None


def not_known(error=None):
    """Why a date is empty. Without an error: the first day that is not in the list of bank holidays."""
    error = error or NoHolidays("bank_holidays_england", rules.holidays_end() + timedelta(1))
    return say("rules_need_checking", rule=error.rule, date=in_words(error.day))


def date_of(words, today):
    text = " ".join((words or "").lower().replace(",", " ").split())
    if not text:
        return None
    if whole := as_date(text):
        return whole
    if re.search(r"\bnext\b", text):  # "next Friday" can be this week's or the one after it
        return None
    if re.search(TOMORROW, text):
        return (today + timedelta(1)).isoformat()
    if re.search(TODAY, text):
        return today.isoformat()
    if found := re.search(r"\b(?:in|within) (\d+|" + "|".join(SMALL) + r") (working )?(day|week)s?\b", text):
        count = SMALL.get(found[1]) or int(found[1])
        try:
            return (add_working_days(today, count) if found[2] else today + timedelta(count * (len(WEEK) if found[3] == "week" else 1))).isoformat()
        except (NoHolidays, OverflowError):  # so far ahead that nobody knows the bank holidays. A person gives the day
            return None
    if re.search(r"\bend of (the |this )?week\b", text):
        return _weekday("fri", today).isoformat()
    weekday, month = re.search(WEEKDAY, text), re.search(MONTH, text)
    number = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", text)
    if number and (month or weekday or re.search(r"\d(st|nd|rd|th)\b", text)):
        found = _day(int(number[1]), month and month[1], today)
        return None if not found or weekday and WEEK[found.weekday()] != weekday[1] else found.isoformat()
    return _weekday(weekday[1], today).isoformat() if weekday else None


def _weekday(name, today):
    """The first such day after today."""
    return today + timedelta((WEEK.index(name) - today.weekday() - 1) % len(WEEK) + 1)


def _day(number, month, today):
    """The first day after today with this number, and this month when it was said."""
    first = date(today.year, today.month, 1)
    for ahead in range(len(MONTHS) + 1):
        year, index = first.year + (first.month - 1 + ahead) // len(MONTHS), (first.month - 1 + ahead) % len(MONTHS)
        if month and MONTHS[index] != month:
            continue
        try:
            found = date(year, index + 1, number)
        except ValueError:
            found = None
        if found and found >= today:
            return found
        if month and not found:
            return None
    return None
