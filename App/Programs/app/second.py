"""Compares what the AI model read with the text of the paper: from the file itself, or from the second reading tool for a scan or photo."""
import re
from datetime import date

from rapidfuzz import fuzz

MONTHS = "january february march april may june july august september october november december".split()
# Letters and numbers that look the same in print. "rn" and "m" are the only two letters that a reading tool often joins
LOOK_ALIKE = str.maketrans("01i|5", "ollls")


EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)
POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b", re.I)
LIKE_A_POSTCODE = re.compile(r"\b(?=[A-Z0-9 ]*\d)[A-Z][A-Z0-9]{1,3} ?[A-Z0-9]{3}$")  # the last words of an address in capitals, with a number in them
POINTS = re.compile(r"\b\d{1,3}(\.\d{3})+\b")  # 72.000


def no_such_postcode(address):
    """The words that stand in the place of a British postcode, when no postcode can look like them. Nothing for an address that ends in another way, such as one abroad."""
    found = LIKE_A_POSTCODE.search(address.strip(" ."))
    return found[0] if found and not POSTCODE.search(address) else None


def as_date(text):
    """14 March 1988, 14/03/1988 or 1988-03-14 as 1988-03-14. The day comes first, as in the United Kingdom."""
    text = str(text).lower()
    found = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s.,-]+([a-z]{3,9})[\s.,-]+(\d{4})\b", text)
    if found:
        months = [n for n, name in enumerate(MONTHS, 1) if name.startswith(found[2]) or found[2] == "sept" and n == 9]
        parts = (found[3], months[0], found[1]) if len(months) == 1 else None
    elif found := re.search(r"\b(\d{4})-(\d\d)-(\d\d)\b", text):
        parts = found.groups()
    elif found := re.search(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b", text):
        parts = (found[3], found[2], found[1])
    else:
        parts = None
    try:
        return date(*map(int, parts)).isoformat() if parts else None
    except ValueError:
        return None


def pieces(text):
    return re.findall(r"[^\W_]+", str(text).lower())


def _look(piece):
    return piece.replace("rn", "m").translate(LOOK_ALIKE)


def is_in(value, text):
    """True when these words stand in the text one after the other. Spaces and commas do not matter, and neither do look-alikes such as O and 0."""
    wanted, there = "".join(map(_look, pieces(value))), list(map(_look, pieces(text)))
    if not wanted:
        return False
    for start in range(len(there)):
        joined = ""
        for piece in there[start:]:
            joined += piece
            if joined == wanted:
                return True
            if len(joined) >= len(wanted) or not wanted.startswith(joined):
                break
    return False


def agrees(detail, value, texts):
    """True when one of the texts holds this value."""
    if detail.kind == "choice":
        return any(_ticked(detail, text) == value for text in texts)
    if detail.kind == "date":
        return any(value == as_date(line) or value in _dates(line) for text in texts for line in text.splitlines())
    return any(is_in(value, text) for text in texts)


def _dates(line):
    found = re.findall(r"\b\d{1,2}(?:st|nd|rd|th)?[\s.,-]+[a-zA-Z]{3,9}[\s.,-]+\d{4}\b|\b\d{4}-\d\d-\d\d\b|\b\d{1,2}[/.]\d{1,2}[/.]\d{4}\b", line)
    return {as_date(one) for one in found}


def _ticked(detail, text):
    """The choice with an X in front of it, when there is exactly one. A reading tool may add a bracket or leave out the space, and read "I applied" as "| applied"."""
    found = [option for option in detail.choices if _crossed(option, text)]
    return found[0] if len(found) == 1 else None


def _crossed(option, text, cross=r"(?<!\w)x\W*(i\W+)?"):
    words = [word for word in pieces(option) if len(word) > 1]
    return re.search(cross + r"\W+(?:\w\W+)?".join(words) + r"\b", text, re.I) is not None


def ticked(detail, texts):
    """The choice that has the cross in the first text that shows exactly one."""
    return next(filter(None, (_ticked(detail, text) for text in texts)), None)


def no_cross(detail, text):
    """True when the text shows each choice, and no cross at any of them."""
    return all(_crossed(option, text, "") for option in detail.choices) and not any(_crossed(option, text) for option in detail.choices)


def nearest(detail, value, texts):
    """What the second reader has in the place of this value, to show both to a person. Nothing when it has nothing alike."""
    if detail.kind == "choice":
        return ticked(detail, texts) or ""
    if detail.kind == "date":  # both are written as 1990-01-17, so one wrong number still makes them alike
        there = sorted(one for text in texts for line in text.splitlines() for one in _dates(line) if one)
        closest = max(there, key=lambda one: fuzz.ratio(str(value), one), default="")
        return closest if fuzz.ratio(str(value), closest) >= 80 else ""
    best = ("", 0)
    for text in texts:
        for line in text.splitlines():
            found = fuzz.partial_ratio_alignment(str(value).lower(), line.lower()) if len(line) * 2 >= len(str(value)) else None
            if found and found.score > best[1]:
                start, end = line.rfind(" ", 0, found.dest_start + 1) + 1, line.find(" ", max(found.dest_end - 1, 0))
                best = (line[start:end if end >= 0 else None].strip(), found.score)
    return best[0] if best[1] >= 60 else ""


def place(detail, value, texts):
    """The line of the paper where the value stands."""
    for text in texts:
        lines = text.splitlines()
        for size in (1, 2, 3, 4):  # an address in a letter goes over several lines
            for n in range(len(lines)):
                part = "\n".join(lines[n:n + size])
                if agrees(detail, value, [part]) if detail.kind != "date" else value in _dates(part):
                    return " / ".join(lines[n:n + size]).strip()
    return ""
