"""The fixed texts, from texts.json. A number in a text comes from its rule."""
import json
import re
from pathlib import Path

from app import pages, rules

FILE = Path(__file__).resolve().parent.parent / "texts.json"
GAP = re.compile(r"\{(\w+)\}")


def load():
    return json.loads(FILE.read_text(encoding="utf-8"))


def write(name, day, case=None, /, **values):
    """The text of this day. values: what is not a rule, such as a name. case: the days that decide about the rules in it."""
    text = max((one for one in load()[name]["words"] if (one["from"] or "") <= day.isoformat()), key=lambda one: one["from"] or "")["text"]
    return GAP.sub(lambda gap: _shown(values[gap[1]] if gap[1] in values else case[gap[1]]), text)


def _shown(value):
    return f"{value:,}" if isinstance(value, int) else str(value)


def is_a_version_of(name, words):
    """True for each version of this text, with any number in it. So a form that was printed with an older sentence is still recognised."""
    return any(re.fullmatch("".join(r"\d[\d,]*" if place % 2 else re.escape(part) for place, part in enumerate(GAP.split(one["text"]))), words) for one in load()[name]["words"])


def rules_in(text):
    return [name for name in GAP.findall(text) if name in rules.load()["rules"]]


def no_rule(today, gap):
    """gap: the rules.NoRule that says what is missing."""
    return write("no_rule", today, when=gap.when, what=gap.what[0].lower() + gap.what[1:])


def day_or_gap(today, find, tell):
    """A date in words. find: gives the date. tell: whether this person reads which rule is missing. Only New Business does."""
    try:
        return pages.day(find().isoformat())
    except rules.NoRule as gap:
        return no_rule(today, gap) if tell else "Not known yet"
