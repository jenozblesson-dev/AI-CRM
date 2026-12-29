"""The fixed messages, tasks and warnings. They are in texts.json, each with a name and a start date, and the numbers in them come from rules.json."""
import json
import string
from pathlib import Path

from app import rules

TEXTS = json.loads((Path(__file__).resolve().parent.parent / "texts.json").read_text(encoding="utf-8"))


def say(name, day=None, **details):
    """The words that count on this day, or today. details: what only the code knows, such as the name of a client."""
    return _fill(rules.on_day(TEXTS[name]["words"], day)["text"], day, details)


def every_version(name, **details):
    """The words of all times, to find a task again that was made under older words."""
    return [_fill(one["text"], one["from"], details) for one in TEXTS[name]["words"]]


def _fill(words, day, details):
    needed = {key for _, key, _, _ in string.Formatter().parse(words) if key}
    return words.format(**{key: rules.value(key, day) for key in needed - set(details)}, **details)
