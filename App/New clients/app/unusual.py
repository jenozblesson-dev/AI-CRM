"""The 4 signs of document 09 that a paper may have been changed, and details that are not the same on two papers.

The rules only name what they see. They never say what it means: many honest files were changed after they were made.
"""
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app import dates, files, form, second_reader
from app.pages import day

EDITORS = re.compile(r"photoshop|gimp|canva|illustrator|affinity|pixelmator|paint|inkscape|coreldraw|photopea", re.IGNORECASE)
THE_NUMBER = "number"  # ends the code of this question
NOT_FOR_THE_CHECKS = ("A National Insurance number stands on this paper, or it is a page of our application form. It can't be used for the checks. "
                      "Ask the client for another copy without the number.")
COMPARED = {"address": "address", "date_of_birth": "date of birth", "nationality": "nationality"}
NUMBER = re.compile(r"(?<![A-Z0-9])[A-Z]{2}[\s.-]*(\d[\s.-]*){6}[A-D](?![A-Z0-9])", re.IGNORECASE)  # a National Insurance number
ITS_NAME = "nationalinsurancenumber"  # as on our form
GROUP = re.compile(r"\b(all|every|each|any|future|my|his|her|their|settlor's)\b[^.\n]{0,20}\b(children|grandchildren|descendants|issue|relatives|family)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Facts:
    """What the file itself shows."""
    code: str
    pictures: frozenset
    changed: str = None
    editor: str = None
    other_words: bool = False


def facts(file):
    seen = files.tried(Path(file).stat, file, files.PAPER)
    return _facts(str(file), seen.st_mtime_ns, seen.st_size)


@lru_cache(maxsize=2000)
def _facts(file, _time, _size):
    """Each file is looked at once, until it changes."""
    data = files.read(file)
    code = hashlib.sha256(data).hexdigest()
    try:
        return _of_a_pdf(PdfReader(io.BytesIO(data)), code) if data.startswith(b"%PDF") else _of_a_picture(Image.open(io.BytesIO(data)), code)
    except (PyPdfError, OSError, ValueError, KeyError):
        return Facts(code, frozenset())  # the CRM has filed it, so it could be opened there. Without facts there is no sign


def has_the_number(file):
    """True when a National Insurance number stands on this paper, or the words that stand beside it on our form. A picture is read by the second tool."""
    seen = files.tried(Path(file).stat, file, files.PAPER)
    return _has_the_number(str(file), seen.st_mtime_ns, seen.st_size)


@lru_cache(maxsize=2000)
def _has_the_number(file, _time, _size):
    data = files.read(file)
    try:
        if not data.startswith(b"%PDF"):
            return _names_it(_words_of(Image.open(io.BytesIO(data))))
        for page in PdfReader(io.BytesIO(data)).pages:
            if _names_it(page.extract_text()) or any(_names_it(_words_of(one.image)) for one in page.images if _fills(one.image)):
                return True
    except (PyPdfError, OSError, ValueError, KeyError):
        pass  # as in _facts. The AML part looks once more
    return False


def _words_of(picture):
    return "\n".join(" ".join(word for word, *_ in line) for line in second_reader.lines(ImageOps.exif_transpose(picture)))


def _names_it(text):
    return bool(NUMBER.search(text)) or ITS_NAME in form.letters(text)


def _of_a_pdf(reader, code):
    about = reader.metadata or {}
    made, changed = _moment(about, "creation_date"), _moment(about, "modification_date")
    editor = next((str(about[key]) for key in ("/Creator", "/Producer") if EDITORS.search(str(about.get(key) or ""))), None)
    pictures, other_words = [], False
    for page in reader.pages[:form.MOST_PAGES]:
        images = list(page.images)
        pictures += [hashlib.sha256(one.data).hexdigest() for one in images]
        words = _long_words(page.extract_text())
        if len(images) == 1 and len(words) > 5 and _fills(images[0].image):
            seen = {word for line in second_reader.lines(images[0].image) for word, *_ in line for word in _long_words(word)}
            other_words = other_words or len(words & seen) < len(words) / 2
    return Facts(code, frozenset(pictures), _changed_in_words(made, changed), editor, other_words)


def _moment(about, name):
    try:
        return getattr(about, name, None)
    except ValueError:
        return None


def _of_a_picture(picture, code):
    seen = picture.getexif()
    software, changed, made = str(seen.get(305) or ""), _photo_time(seen.get(306)), _photo_time(seen.get_ifd(0x8769).get(36867))
    return Facts(code, frozenset(), _changed_in_words(made, changed), software if EDITORS.search(software) else None)


def _photo_time(text):
    try:
        return datetime.strptime(str(text), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def _changed_in_words(made, changed):
    if not made or not changed or (changed.replace(tzinfo=None) - made.replace(tzinfo=None)).total_seconds() <= 60:
        return None
    return f"The file says that it was made on {day(made.date().isoformat())} and changed on {day(changed.date().isoformat())}."


def _fills(picture):
    """A picture of a whole page, and not a logo."""
    return min(picture.size) > 600


def _long_words(text):
    return {form.letters(word) for word in text.split() if len(form.letters(word)) > 3}


def signs(paper, file, others, today):
    """[(code, words)]. others: [(whose, paper, file)] that were there before this one."""
    ours, found = facts(file), []
    if ours.changed:
        found.append(("changed", ours.changed))
    if ours.editor:
        found.append(("editor", f"The file says that it was made with a picture editor: {ours.editor}."))
    for whose, _, other in others:
        theirs = facts(other)
        if theirs.code == ours.code or ours.pictures & theirs.pictures:
            found.append(("same", f"The same {'file' if theirs.code == ours.code else 'picture'} already belongs to {whose}."))
            break
    issued, ends = dates.day_of(paper["issue_date"]), dates.day_of(paper["expiry_date"])
    if issued and issued > today:
        found.append(("date", f"The paper is dated {day(paper['issue_date'])}, and that day has not come yet."))
    elif issued and ends and ends < issued:
        found.append(("date", f"The paper ran out on {day(paper['expiry_date'])}, before it was issued on {day(paper['issue_date'])}."))
    if ours.other_words:
        found.append(("words", "The words in the file are not the words in its picture."))
    return found


def differences(paper, person):
    """[(detail, on the form, on the paper)]"""
    read = paper["read"]
    return [(name, person[key], read[key]) for key, name in COMPARED.items() if read.get(key) and person.get(key) and not form.same_words(read[key], person[key])]


def names_a_group(file, people):
    """True when a trust deed says "all my grandchildren" and not each name. A deed that another program holds is no answer: the tool looks again in the next round."""
    names = " ".join(who["full_name"] for who in people if who["role"] == "Beneficiary")
    try:
        text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(files.read(file))).pages[:form.MOST_PAGES]) if str(file).lower().endswith(".pdf") else ""
    except (PyPdfError, OSError, ValueError, KeyError):
        text = ""
    return bool(GROUP.search(names) or GROUP.search(text))
