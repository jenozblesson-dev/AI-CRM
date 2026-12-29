"""The second reading tool for scans and photos. It knows nothing of what the AI model read, so the two can be compared.

Its name is in settings.json, and only this file knows the tools. rapidocr is a part of the CRM's own Python environment, with its
reading models inside. tesseract is a separate free program, and the second choice.
"""
import io
import logging
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from PIL import Image

from app.model import settings

WINDOWS_PLACE = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
SURE = 0.85
_one_at_a_time = threading.Lock()


class SecondReaderMissing(Exception):
    """The second reading tool is not on this laptop."""


@dataclass(frozen=True)
class Piece:
    """A word or a part of a line, with its place."""
    text: str
    left: float
    top: float
    width: float
    height: float
    sure: float  # 0 to 1


def read(clean):
    """The text of a page, read twice: as it is, and smaller. One of them often finds what the other one misses. Also the words with their places, of both."""
    smaller = clean.resize((clean.width * 6 // 10, clean.height * 6 // 10), Image.Resampling.LANCZOS)
    if settings()["second_reader"] == "tesseract":
        first, second = _tesseract_words(clean), _tesseract_words(smaller)
        return [as_text(first), _tesseract(clean, "--psm", "11"), as_text(second)], first, _as_large(second, clean, smaller)
    first, second = _rapid(clean), _rapid(smaller)
    return [as_text(first), as_text(second)], first, _as_large(second, clean, smaller)


def _as_large(pieces, clean, smaller):
    """The places on the smaller picture, as places on the whole one."""
    times = clean.width / smaller.width
    return [Piece(one.text, one.left * times, one.top * times, one.width * times, one.height * times, one.sure) for one in pieces]


def clear_letters(picture):
    """How many letters stand in words that the tool is sure of. A page on its side or upside down has hardly any."""
    found = _tesseract_words(picture) if settings()["second_reader"] == "tesseract" else _rapid(picture)
    return sum(len(one.text) for one in found if one.sure > SURE and one.width > one.height and any(len(word) > 2 and word.isalpha() for word in one.text.split()))


def as_text(pieces):
    """The pieces as lines of text. Pieces belong to the same line when their middles are at the same height."""
    lines = []
    for one in sorted(pieces, key=lambda one: one.top + one.height / 2):
        middle = one.top + one.height / 2
        line = next((line for line in reversed(lines[-3:]) if abs(line[-1].top + line[-1].height / 2 - middle) < min(one.height, line[-1].height) * 0.5), None)
        if line:
            line.append(one)
        else:
            lines.append([one])
    return "\n".join(" ".join(one.text for one in sorted(line, key=lambda one: one.left)) for line in lines)


@cache
def _rapid_engine():
    try:
        from rapidocr import RapidOCR
    except ImportError:
        raise SecondReaderMissing from None
    logging.getLogger("RapidOCR").setLevel(logging.ERROR)
    return RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False})  # the page is upright already


def _rapid(picture):
    import numpy

    with _one_at_a_time:
        found = _rapid_engine()(numpy.array(picture.convert("RGB")))
    if not found.txts:
        return []
    return [Piece(text.strip(), *box.min(axis=0).tolist(), *(box.max(axis=0) - box.min(axis=0)).tolist(), sure) for text, box, sure in zip(found.txts, found.boxes, found.scores) if text.strip()]


def _tesseract(picture, *options, output="txt"):
    program = shutil.which("tesseract") or (str(WINDOWS_PLACE) if WINDOWS_PLACE.exists() else None)
    if not program:
        raise SecondReaderMissing
    data = io.BytesIO()
    picture.save(data, "PNG")
    done = subprocess.run([program, "stdin", "stdout", "-l", "eng", "--dpi", "200", *options, *([] if output == "txt" else [output])], input=data.getvalue(), capture_output=True, timeout=120,
                          env=os.environ | {"OMP_THREAD_LIMIT": "1"})  # one thread is quicker for one page
    return done.stdout.decode("utf-8", "replace")


def _tesseract_words(picture):
    found = []
    for row in _tesseract(picture, "--psm", "4", output="tsv").splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) == 12 and cells[11].strip() and float(cells[10]) >= 0:
            found.append(Piece(cells[11].strip(), *map(int, cells[6:10]), float(cells[10]) / 100))
    return found
