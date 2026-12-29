"""Cuts the part of a scan where one detail stands, so that the AI model can look at it once more, larger (section 11, "What is worth trying for scans").

The second reading tool says where something stands, and also reads this part once more. What it read there is never shown to the model, so the two readings stay independent.
"""
import io
import re

from PIL import Image
from rapidfuzz import fuzz

from app import second, second_reader

ALIKE = 60  # a misread value is still this much like the words in its place
SAME = 85
WIDE, MOST = 1000, 4  # a part is made this many dots wide, but never more than 4 times as large
BELOW = 1.7  # the next line of an address
TITLE_LINES = 13  # the title of a paper and what it says first
BEFORE_WORDS = re.compile(r"^(\[?[xX]?\]?\s?|[^\w\s]\s*)+(?=\w)")  # the box in front of an option, as the tool reads it


def picture(page, box):
    """The part of the page, larger, as a picture for the model."""
    left, top, right, foot = box
    part = page.clean.crop((max(0, round(left)), max(0, round(top)), min(page.clean.width, round(right)), min(page.clean.height, round(foot))))
    times = min(MOST, max(1, WIDE / part.width))
    data = io.BytesIO()
    part.convert("RGB").resize((round(part.width * times), round(part.height * times)), Image.Resampling.LANCZOS).save(data, "JPEG", quality=92)
    return data.getvalue()


def read_again(page, box):
    """What the second reading tool reads on this part of the page, larger. It does not know what the model has, and the model does not get to know this."""
    if box not in page.closer:
        with Image.open(io.BytesIO(picture(page, box))) as part:
            page.closer[box] = second_reader.read(part)[0]
    return page.closer[box]


def where(page, detail, value, person):
    """(left, top, right, foot) of the place of this detail, or nothing. value: what the model read, or nothing. person: the number of the person on this page, or nothing."""
    if not page.clean or not page.pieces:
        return None
    if detail.choices:
        return _boxes(page.pieces, detail.choices)
    if page.is_form:  # a value that stands somewhere else on the form is no second reading of this place
        found = on_form(page, detail, person)
        return found.box if found and found.text and not found.empty else None
    if detail.kind == "date" and re.fullmatch(r"\d{4}-\d\d-\d\d", str(value)):  # a paper writes it as 14 March 1988
        year, month, day = str(value).split("-")
        value = f"{int(day)} {second.MONTHS[int(month) - 1]} {year}"
    return _words(page.pieces, str(value), "address" in detail.key) if value else None


def each_box(page, detail):
    """{option: (left, top, right, foot)}: each box to tick by itself, with its words. Nothing when the place of one of them is not known."""
    if not page.clean or not page.pieces:
        return {}
    found = {}
    for option in detail.choices:
        if page.layout and (box := page.layout.box(option)):
            found[option] = box
        elif len(alike := [one for one in page.pieces if _option(option, one.text)]) == 1:
            one, = alike
            before = 0 if BEFORE_WORDS.match(one.text) else 2.2  # the box itself was read as a part of the words, or stands in front of them
            found[option] = one.left - (before + 0.3) * one.height, one.top - one.height * 0.3, one.left + one.width + one.height * 0.2, one.top + one.height * 1.3
    return found if len(found) == len(detail.choices) else {}


def on_form(page, detail, person):
    """The place below the printed label of this detail, or nothing."""
    return next((one for one in page.places if one.box and one.key == detail.key and one.person == person), None)


def title(page):
    """The upper part of the page, as far as its first lines go."""
    if not page.clean or not page.pieces:
        return None
    first = sorted(page.pieces, key=lambda one: one.top)[:TITLE_LINES]
    return _around(first)


def _around(pieces, before=1.0):
    high = max(one.height for one in pieces)
    return (min(one.left for one in pieces) - before * high, min(one.top for one in pieces) - high, max(one.left + one.width for one in pieces) + high, max(one.top + one.height for one in pieces) + high)


def _boxes(pieces, choices):
    """The row with the most of these options. The box stands in front of its words."""
    best, most = None, 0
    for start in pieces:
        row = [one for one in pieces if abs(one.top + one.height / 2 - start.top - start.height / 2) < start.height * 0.7]
        options = [[one for one in row if _option(choice, one.text)] for choice in choices]
        if sum(map(bool, options)) > most:
            best, most = [one for found in options for one in found], sum(map(bool, options))
    if not best or most < min(2, len(choices)):  # one word such as "Phone" can also be a label
        return None
    left, top, right, foot = _around(best, 3.0)
    high = max(one.height for one in best)
    return left, top + high * 0.5, right, foot - high * 0.5


def _option(choice, text):
    choice, text = choice.lower(), text.lower().strip()
    return fuzz.ratio(choice, BEFORE_WORDS.sub("", text).rstrip(".")) >= SAME or len(text) > len(choice) + 3 and fuzz.partial_ratio(choice, text) >= 95


def _words(pieces, value, is_address=False):
    """The words that are most like the value. An address can go over several lines, so its other parts close by belong to it, and what stands directly below, such as the postcode."""
    value = value.lower()
    marks = {n: fuzz.partial_ratio(value, one.text.lower()) for n, one in enumerate(pieces) if len(one.text) >= min(4, len(value))}
    if not marks:
        return None
    best = max(marks, key=lambda n: (marks[n] * min(1, len(pieces[n].text) / len(value)) ** 0.25, -n))
    if marks[best] < ALIKE:
        return None
    middle = pieces[best]
    close = [pieces[n] for n, mark in marks.items() if mark >= SAME - 10 and abs(pieces[n].left - middle.left) < 3 * middle.height and abs(pieces[n].top - middle.top) < 5 * middle.height] if is_address or "," in value else []
    left, top, right, foot = _around([middle, *close])
    return left, top, right, foot + (BELOW * middle.height if is_address else 0)
