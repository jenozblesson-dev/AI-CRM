"""Works out where each box of our own application form stands on a scan, when its small labels cannot be read (section 11, "The company's own form").

The layout comes from the empty form, Shared/application-form.pdf, and never from a filled in paper. The headings that the second reading tool found on the scan must fit it.
If they do not fit, there is no layout, and a person looks.
"""
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from pypdf import PdfReader
from rapidfuzz import fuzz

from app.second_reader import Piece

EMPTY_FORM = Path(__file__).resolve().parent.parent.parent / "Shared" / "application-form.pdf"
LARGE = 10.0  # points. Headings and the words beside the boxes to tick have this size or more, and can still be read on a poor scan
ALIKE = 88
ENOUGH = 6  # headings that must fit
LEFT_OUT = 0.2  # the part of the headings that may be somewhere else, for example because a word was read together with its X
FITS = 0.6  # of the height of a line: how far a heading may stand from its place
TALL = 1.4  # the height of a line as the second tool sees it, for each point of the letters
MIDDLE = 0.35  # the middle of small letters above their line
BOX = 20.0, 3.0  # a box to tick stands this far before its words, and the picture of it ends this far behind them


@dataclass(frozen=True)
class Printed:
    """Printed words of the empty form, with their place in points from the top left."""
    text: str
    left: float
    middle: float
    size: float


@cache
def printed():
    """[the printed words of each page]. Nothing when the empty form is not there."""
    if not EMPTY_FORM.exists():
        return []
    pages = []
    for page in PdfReader(EMPTY_FORM).pages:
        words, tall = [], float(page.mediabox.height)

        def keep(text, _, place, __, size, words=words, tall=tall):
            if text.strip():
                words.append(Printed(text.strip(), place[4], tall - place[5] - MIDDLE * size, size))
        page.extract_text(visitor_text=keep)
        pages.append(words)
    return pages


@dataclass(frozen=True)
class Layout:
    """One page of the form, as it stands on this scan."""
    words: tuple
    across: tuple  # (times, plus): from points to dots
    down: tuple

    def piece(self, one):
        """Printed words of the form, as if the second tool had read them on this scan."""
        high = one.size * TALL * self.down[0]
        return Piece(one.text, self.across[0] * one.left + self.across[1], self.down[0] * one.middle + self.down[1] - high / 2, len(one.text) * one.size / 2 * self.across[0], high, 1.0)

    def pieces(self):
        return [self.piece(one) for one in self.words]

    def box(self, option):
        """(left, top, right, foot) of one box to tick with its words, or nothing."""
        found = next((self.piece(one) for one in self.words if one.text.rstrip(".") == option), None)
        if not found:
            return None
        before, behind = (part * self.across[0] for part in BOX)
        return found.left - before, found.top - found.height * 0.3, found.left + found.width * 1.1 + behind, found.top + found.height * 1.3


def on(pieces):
    """The layout of the page of the form that these pieces show, or nothing when too few headings fit."""
    best = None
    for words in printed():
        pairs = _pairs(words, pieces)
        if len(pairs) >= ENOUGH and (not best or len(pairs) > best[0]) and (fitted := _fitted(pairs)):
            best = len(pairs), Layout(tuple(words), *fitted)
    return best and best[1]


def _pairs(words, pieces):
    """[(printed heading, the piece on the scan)] for the words that stand on the page only once."""
    pairs = []
    for one in words:
        if one.size < LARGE or sum(other.text == one.text for other in words) > 1:
            continue
        marks = sorted(((fuzz.ratio(one.text.lower(), piece.text.lower()), n) for n, piece in enumerate(pieces)), reverse=True)
        if marks and marks[0][0] >= ALIKE and (len(marks) == 1 or marks[0][0] > marks[1][0]):
            pairs.append((one, pieces[marks[0][1]]))
    return pairs


def _fitted(pairs):
    """((times, plus) across, (times, plus) down), when the headings stand where the empty form has them. One that was misread, or that stands elsewhere, is left out, but never many of them."""
    most, pairs = round(len(pairs) * LEFT_OUT), list(pairs)
    for _ in range(most + 1):
        across = _line([(one.left, piece.left) for one, piece in pairs])
        down = _line([(one.middle, piece.top + piece.height / 2) for one, piece in pairs])
        if not across or not down:
            return None
        off = [max(abs(across[0] * one.left + across[1] - piece.left) / 2, abs(down[0] * one.middle + down[1] - piece.top - piece.height / 2)) / (one.size * TALL * down[0]) for one, piece in pairs]
        if max(off) <= FITS:
            return (across, down) if 0.94 < across[0] / down[0] < 1.06 else None
        del pairs[off.index(max(off))]
    return None


def _line(points):
    """The straight line through these points with the smallest differences."""
    x, y = sum(one for one, _ in points) / len(points), sum(one for _, one in points) / len(points)
    wide = sum((one - x) ** 2 for one, _ in points)
    if not wide:
        return None
    times = sum((one - x) * (other - y) for one, other in points) / wide
    return (times, y - times * x) if times > 0 else None
