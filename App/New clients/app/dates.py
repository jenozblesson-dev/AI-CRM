"""Days, months and working days. The numbers are in rules.json."""
import calendar
from datetime import date, timedelta

from app import rules

SATURDAY, MONTHS = calendar.SATURDAY, len(calendar.month_name) - 1


def is_working_day(day):
    return day.weekday() < SATURDAY and day.isoformat() not in rules.value("bank_holidays_england", day)


def add_working_days(day, count):
    """The day a number of working days later. The first day is day 0, even on a weekend."""
    while count:
        day += timedelta(1)
        count -= is_working_day(day)
    return day


def add_working_days_or_weekdays(day, count):
    """For a line that only our own people see. When the list of bank holidays has ended, it may come a day early."""
    try:
        return add_working_days(day, count)
    except rules.NoRule:
        while count:
            day += timedelta(1)
            count -= day.weekday() < SATURDAY
        return day


COUNTED_IN_WORKING_DAYS = "first_reminder", "second_reminder", "days_open", "days_reply", "second_check_days"


def missing_soon(today):
    """What stops a date that this tool will need, such as the bank holidays of a year that nobody has added yet. None when nothing is missing."""
    try:
        add_working_days(today, max(rules.value(name, today) for name in COUNTED_IN_WORKING_DAYS))
    except rules.NoRule as gap:
        return gap


def end_of_holidays(today):
    """The last day of the list of bank holidays, from some months before it on. Until then None."""
    end = date(rules.last_year("bank_holidays_england"), MONTHS, calendar.monthrange(today.year, MONTHS)[1])
    return end if today >= months_before(end, rules.value("holidays_told_before", today)) else None


def end_of_yearly_numbers(today):
    """The last day of a tax year whose next numbers nobody has added yet, from some months before the new year on. Until then None."""
    new_year = rules.first_day_without_numbers()
    return new_year - timedelta(1) if today >= months_before(new_year, rules.value("tax_year_told_before", today)) else None


def months_before(day, count):
    """The same day some months earlier. Before 31 May comes 28 or 29 February, because there is no 31 February."""
    months = day.year * MONTHS + day.month - 1 - count
    year, month = months // MONTHS, months % MONTHS + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def age(born, on):
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def day_of(text):
    return date.fromisoformat(text) if text else None
