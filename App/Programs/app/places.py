"""Finds the places of the application form, and says which ones are empty. A fixed rule, and never the AI model (section 8, "Not read is not the same as missing").

"Missing on the paper" may only be said when the place was found and nothing stands in it. For a scan, the second reading tool must
find no word there, and the picture must be blank there too, so that a smudge is never called empty. In all other cases: we could not read this.
"""
import re
from dataclasses import dataclass
from statistics import median

from rapidfuzz import fuzz

# {our name for the detail: the words above its place on the form}
LABELS = {
    "company": "Name of the company or trust (leave empty for people)", "company_country": "Country where the company or trust is based", "first_amount": "Amount of the first payment (pounds)",
    "amount": "Total amount you plan to invest (pounds)", "source_of_wealth": "Where does the money come from? Please use your own words.", "main_contact": "Name of the main contact", "phone": "Phone number",
    "email": "Email address", "letters_to": "Address for letters", "full_name": "Full name", "date_of_birth": "Date of birth", "address": "Home address with postcode", "country": "Country where you live",
    "nationality": "Nationality", "job": "Job", "role": "Role, such as trustee", "share_owned": "Share owned (%)"}
PERSON = re.compile(r"Person ?(\d)", re.I)
OTHER_LINES = re.compile(r"\d+\. |Person \d|How do you want us to contact you|Fernhaven Wealth is a made-up company")  # printed lines that can follow an empty place in the text of a PDF
SAME = 88
MORE_LINES = {"source_of_wealth": 3.6}  # places for more than one line, and how much higher they are than the others
INK, MOST_INK = 128, 0.004  # a dot darker than this is ink. A blank place has almost none


@dataclass(frozen=True)
class Place:
    key: str
    person: int  # the number of the person on this page, or nothing
    text: str  # what stands there. For a scan, what the second reading tool found
    empty: bool
    box: tuple = None  # on a picture: left, top, right and foot, with the label above
    calculated: bool = False  # the label could not be read, and the place comes from the layout of the empty form. Then nobody may say that it is empty
    inside: tuple = None  # on a picture: the same place without the label above
    beside: str = None  # in the text of a PDF: the place whose label stands directly behind this one. The next words can belong to either


def on_picture(clean, pieces, more=(), layout=None):
    """clean: the page in black and white. pieces: the words that the second reading tool found, with their places. more: those of its other look at the same page.
    layout: of form_layout.py, for the labels that nobody could read."""
    labels = [(key, one) for one in pieces if (key := _label(one.text))]
    printed = layout.pieces() if layout else []
    calculated = [(key, one) for one in printed if (key := _label(one.text)) and not any(key == other and abs(_middle(one) - _middle(label)) < one.height and abs(one.left - label.left) < one.height * 2 for other, label in labels)]
    labels += calculated
    if not labels:
        return []
    high = median(one.height for _, one in labels)
    persons = sorted((_middle(one), int(found[1])) for one in [*pieces, *printed] if (found := PERSON.fullmatch(one.text.strip())))
    found = []
    for key, label in labels:
        beside = [one.left for _, one in labels if one.left > label.left + label.width and abs(_middle(one) - _middle(label)) < high]
        edge = min(beside, default=clean.width)
        top, foot = _middle(label) + 0.95 * high, _middle(label) + 2.0 * high  # where the words stand, inside the lines around the place
        words = [one for one in [*pieces, *more] if label.left - high < one.left < edge - high / 2 and top - high / 4 < _middle(one) < foot + high / 4]
        spot = clean.crop((round(label.left + high / 2), round(top + high / 4), round(min(label.left + 8 * high, edge - 1.5 * high)), round(foot - high / 5)))
        dots = spot.convert("L").histogram()
        blank = sum(dots) > 0 and sum(dots[:INK]) <= MOST_INK * sum(dots)
        person = max((number for middle, number in persons if middle < _middle(label)), default=None)
        counted = (key, label) in calculated
        found.append(Place(key, person, " ".join(one.text for one in words if one in pieces) or " ".join(one.text for one in words), blank and not words and not counted, (label.left - high, label.top, edge, foot + high / 2 + MORE_LINES.get(key, 0) * high), counted,
                           (label.left - high / 2, top - high / 4, edge, foot + high / 2 + MORE_LINES.get(key, 0) * high)))
    return found


def _middle(piece):
    return piece.top + piece.height / 2


def _label(text):
    best, key = max((fuzz.ratio(text.lower().strip(), words.lower()), key) for key, words in LABELS.items())
    return key if best >= SAME else None


def in_text(text):
    """The places in the real text of a PDF, where each answer stands behind its label."""
    pattern = re.compile("|".join(rf"(?P<{key}>(?<!\w){re.escape(words)})" for key, words in LABELS.items()))
    labels = list(pattern.finditer(text))
    persons = [(one.start(), int(one[1])) for one in PERSON.finditer(text)]
    found = []
    for n, label in enumerate(labels):
        after = labels[n + 1] if n + 1 < len(labels) else None
        words = text[label.end():after.start() if after else len(text)]
        beside = after.lastgroup if after and not words.strip() and "\n" not in words else None
        line = OTHER_LINES.search(words)
        words = words[:line.start()] if line else words
        person = max((number for start, number in persons if start < label.start()), default=None)
        found.append(Place(label.lastgroup, person, " ".join(words.split()), not words.strip(), beside=beside))
    return found
