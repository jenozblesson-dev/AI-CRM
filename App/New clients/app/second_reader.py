"""The tool that reads the words in a picture without the AI model. Its name stands in the settings file of the CRM, and only this file calls it.

RapidOCR runs inside Python and brings its own small files along. Tesseract, the second choice, is a program on the laptop.
"""
import csv
import io
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from app import settings

RAPIDOCR, TESSERACT = "rapidocr", "tesseract"
WINDOWS_PLACE = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
ROOM = 0.12  # RapidOCR draws its frame around a word a little too low, as a share of the height


class NoSecondReader(Exception):
    """The tool is not on this laptop, so a scan or photo has only one reader."""


def name():
    return settings.load()["second_reader"]


def lines(picture):
    """Each line as [(word, left, top, width, height)], in dots of the picture. A sign before a word is left out."""
    found = _tesseract_lines(picture) if name() == TESSERACT else _rapid_lines(picture)
    cleaned = [[(re.sub(r"^[^\w(]+", "", word), *place) for word, *place in line] for line in found]
    return [line for line in ([part for part in line if part[0]] for line in cleaned) if line]


def one_line(picture):
    """The words in a small picture that holds one line."""
    if name() == TESSERACT:
        return " ".join(_tesseract(picture, "--psm", "7").split())
    parts = sorted((words[0][1], " ".join(word[0] for word in words)) for words in _rapid_lines(picture))
    return " ".join(words for _, words in parts)


@lru_cache(maxsize=1)
def _rapidocr():
    try:
        from rapidocr import RapidOCR
    except ImportError as error:
        raise NoSecondReader from error
    return RapidOCR(params={"Global.log_level": "error"})


def _dots(picture):
    import numpy  # comes with RapidOCR

    return numpy.array(picture.convert("RGB"))


def _rapid_lines(picture):
    # The engine remembers its last options, so each one is named
    found = _rapidocr()(_dots(picture), use_det=True, use_cls=False, use_rec=True, return_word_box=True)
    if not found.txts:
        return []
    if not all(found.word_results):  # for one line without words, the engine leaves out the places of all words
        return [_shared_out(words, corners) for words, corners in zip(found.txts, found.boxes)]
    return [[_place(word, corners) for word, _, corners in line] for line in found.word_results]


def _place(word, corners):
    across, down = [float(x) for x, _ in corners], sorted(float(y) for _, y in corners)
    top, low = sum(down[:2]) / 2, sum(down[2:]) / 2
    return word, min(across), top, max(across) - min(across), (low - top) * (1 - ROOM)


def _shared_out(words, corners):
    """The place of each word in a line, by the number of its letters."""
    (a, b), (c, d), (e, f), (g, h) = corners
    found = []
    for part in re.finditer(r"\S+", words):
        start, end = part.start() / len(words), part.end() / len(words)
        found.append(_place(part.group(), [(a + (c - a) * start, b + (d - b) * start), (a + (c - a) * end, b + (d - b) * end),
                                           (g + (e - g) * end, h + (f - h) * end), (g + (e - g) * start, h + (f - h) * start)]))
    return found


def _tesseract(picture, *how):
    program = shutil.which("tesseract") or (str(WINDOWS_PLACE) if WINDOWS_PLACE.exists() else None)
    if not program:
        raise NoSecondReader
    kept = io.BytesIO()
    picture.save(kept, "PNG")
    done = subprocess.run([program, "stdin", "stdout", *how], input=kept.getvalue(), capture_output=True, timeout=120, check=True)
    return done.stdout.decode("utf-8", "replace")


def _tesseract_lines(picture):
    lines = {}
    for row in csv.DictReader(io.StringIO(_tesseract(picture, "--psm", "11", "tsv")), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] == "5" and row["text"].strip():
            lines.setdefault((row["block_num"], row["par_num"], row["line_num"]), []).append((row["text"], *(int(row[key]) for key in ("left", "top", "width", "height"))))
    return list(lines.values())
