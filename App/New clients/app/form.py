"""The second reading of an application form, by fixed rules and without the AI model.

The company has one form, so the place of every box is known: it is taken from the empty form. In a PDF with text, a box holds the text
that lies inside it. A scan or photo is first laid over the empty form, with the printed words as fixed points. Then each small box with
an X is measured, and the second reading tool reads each box with words.
"""
import io
import json
import random
import re
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from pypdf.generic import ContentStream

from app import files, second_reader, texts as texts_file

PROJECT = Path(__file__).resolve().parent.parent
EMPTY_FORM = PROJECT.parent / "Shared" / "application-form.pdf"
PRINTED = PROJECT / "data" / "form-words.json"  # where each printed word is on the empty form
CLOSE = 12  # picture points that a printed word may be away from its place
WIDE, TALL = 595, 842  # the page of the form, A4
DOTS = 3  # picture points for each point of the page, after a scan was laid over the form
MOST_PAGES = 5  # the same limit as in the CRM

FIRST, LAST = "first", "last"  # the page with the product and the money, and the page with the signature
KINDS = {"One single payment": "Single payment", "Monthly payment": "Monthly payment", "Transfer from another provider": "Transfer from another provider"}
OPTIONS = {name: name for name in ("Steady", "Balanced", "Growth")}
ONE_OF = {"first_kind": KINDS, "option": OPTIONS}
WORDS = {"first_amount": (FIRST, "Amount of the first payment (pounds)"), "letters_to": (FIRST, "Address for letters"),
         "ni_number": (LAST, "National Insurance number"), "tax_year": (LAST, "Tax year of this application")}
YES_NO = ("no_ni_number", "old_enough", "lives_in_uk", "within_limit", "own_money")  # the sentences beside these boxes are in texts.json
ISA, ACCOUNT = "Stocks and Shares ISA", "Investment Account"
TICKED, NOT_TICKED, EMPTY, CANNOT_TELL = SIGNS = "[X]", "[ ]", "(empty)", "(cannot tell)"  # what the AI model sees at each place of a page with text
SMALL_BOX = 12  # a box to tick is not higher than this. All others are to write in


class NotTheForm(Exception):
    """The file is not the company's application form, or it cannot be read at all."""


@dataclass
class Page:
    texts: list = field(default_factory=list)  # [(words, x, y)] of a page with text
    rects: list = field(default_factory=list)  # [(x, y, width, height)] on the empty form
    picture: Image.Image = None  # of a scan, laid over the form
    name: str = ""
    read: list = None  # the words in the picture, once they were read

    def png(self):
        return _png(self.picture)

    def words(self):
        if self.read is None:
            self.read = second_reader.lines(self.picture)
        return self.read


@dataclass
class Paper:
    pages: dict  # {FIRST: Page, LAST: Page}
    is_picture: bool
    originals: list  # the pictures as the client sent them
    text: str

    def picture_of(self, key):
        """The part of the page that holds this detail, to show it to a person."""
        name, box = place_of(key)
        x, y, wide, tall = box
        return _png(_cut(self.pages[name].picture, (x - 60, y - 14, wide + 120, tall + 34)))


# The empty form


def _page(page, reader, name):
    texts = []
    page.extract_text(visitor_text=lambda words, cm, tm, _font, _size: words.strip() and texts.append((" ".join(words.split()), cm[4] + tm[4], cm[5] + tm[5])))
    rects = [tuple(map(float, numbers)) for numbers, order in ContentStream(page.get_contents(), reader).operations if order == b"re"] if page.get_contents() is not None else []
    return Page(texts, rects, name=name)


@lru_cache(maxsize=1)
def empty_form():
    reader = PdfReader(EMPTY_FORM)
    return {FIRST: _page(reader.pages[0], reader, FIRST), LAST: _page(reader.pages[-1], reader, LAST)}


@lru_cache(maxsize=1)
def _printed_words():
    return json.loads(PRINTED.read_text(encoding="utf-8"))


def sentence_of(key, page=None):
    """The sentence beside a box, as this page prints it. A picture shows the same places as the empty form."""
    for texts in (page.texts if page else (), empty_form()[LAST].texts):
        for words, _, _ in texts:
            if texts_file.is_a_version_of(f"form_{key}", words):
                return words
    raise LookupError(key)


def _box_of(name, label, small=False, row=0):
    """The box under a label, or the small box to the left of its words."""
    x, y = [(x, y) for words, x, y in empty_form()[name].texts if words == label][row]
    box = box_at(name, x, y)
    if not box or small != (box[3] < SMALL_BOX):
        raise LookupError(label)
    return box


def box_at(name, x, y):
    """The box that belongs to the printed words at this place: a small one to their left, or one to write in below them. None for other words."""
    for box in empty_form()[name].rects:
        left, low, _, tall = box
        if (abs(left + 17 - x) < 1 and abs(low + 3 - y) < 1) if tall < SMALL_BOX else (abs(left - x) < 1 and abs(low + tall + 4 - y) < 1):
            return box
    return None


def _boxes_of(key):
    """[(page, box)]: every box that this detail is read from."""
    if key in WORDS:
        return [(WORDS[key][0], _box_of(*WORDS[key]))]
    if key in ONE_OF:
        return [(FIRST, _box_of(FIRST, label, small=True)) for label in ONE_OF[key]]
    if key in YES_NO:
        return [(LAST, _box_of(LAST, sentence_of(key), small=True))]
    return [(LAST, _box_of(LAST, label, row=row)) for row in range(4) for label in (("Name", "Signature") if key == "signed_by" else ("Date",))]


def place_of(key):
    if key in WORDS:
        return WORDS[key][0], _box_of(*WORDS[key])
    if key in ONE_OF:
        boxes = [_box_of(FIRST, label, small=True) for label in ONE_OF[key]]
        return FIRST, (boxes[0][0], boxes[0][1], boxes[-1][0] - boxes[0][0] + 130, boxes[0][3])
    if key in YES_NO:
        x, y, _, tall = _box_of(LAST, sentence_of(key), small=True)
        return LAST, (x, y, 380, tall)
    x, y, _, tall = _box_of(LAST, "Name", row=3)  # signed_by and signed_on: all four rows
    return LAST, (x, y, 511, 3 * 46 + tall)


# Opening a file


def open_form(file):
    file = Path(file)
    if file.suffix.lower() in (".jpg", ".jpeg", ".png"):
        return _from_pictures([Image.open(io.BytesIO(files.read(file)))])
    try:
        reader = PdfReader(io.BytesIO(files.read(file)))  # a file that another program holds is no wrong form
        texts = [page.extract_text() for page in reader.pages[:MOST_PAGES]]
        if not any(text.strip() for text in texts):
            return _from_pictures([page.images[0].image for page in reader.pages[:MOST_PAGES] if len(page.images)])
        found = {}
        for page, text in zip(reader.pages, texts):
            name = _which_page(text)
            if name:
                found.setdefault(name, _page(page, reader, name))
    except (PyPdfError, OSError, KeyError, ValueError) as error:
        raise NotTheForm(str(file.name)) from error
    if set(found) != {FIRST, LAST}:
        raise NotTheForm(file.name)
    return Paper(found, False, [], "\n".join(texts))


def _which_page(text):
    for name, words in ((FIRST, "1. Who is applying?"), (LAST, "10. Signature")):
        if words in text:
            return name
    return None


def _from_pictures(pictures):
    pages, texts, originals = {}, [], []
    for picture in pictures:
        picture = _even_light(ImageOps.exif_transpose(picture).convert("L"))
        name, laid, words, upright = _lay_over_form(picture)
        originals.append(upright)
        texts.append(words)
        if name:
            pages.setdefault(name, Page(picture=laid, name=name))
    if set(pages) != {FIRST, LAST}:
        raise NotTheForm("the pages of the form were not found")
    return Paper(pages, True, originals, "\n".join(texts))


# Laying a scan over the empty form


def _png(picture):
    kept = io.BytesIO()
    picture.save(kept, "PNG")
    return kept.getvalue()


def _fixed_points(lines, printed):
    """Pairs of the same printed words: where they are on the form, and where they are in the picture. The longest lines go first."""
    free = [list(line) for line in lines]
    points = []
    for line in sorted(printed, key=lambda words: -sum(len(word[0]) for word in words)):
        wanted, best = " ".join(word[0] for word in line).lower(), (0.84, None, 0)
        for seen in free:
            for start in range(len(seen)):
                close = SequenceMatcher(None, " ".join(word[0] for word in seen[start:start + len(line)]).lower(), wanted).ratio()
                if close > best[0]:
                    best = (close, seen, start)
        if best[1] is None:
            continue
        found = best[1][best[2]:best[2] + len(line)]
        del best[1][best[2]:best[2] + len(line)]
        for (word, left, base, right), (read, x, top, wide, tall) in zip(line, found):
            if word == read:
                points += [((left, base), (x, top + tall)), ((right, base), (x + wide, top + tall))]
    return points


def _solve(rows, goals):
    """Least squares, by Gauss. Small enough to do without another package."""
    size = len(rows[0])
    grid = [[sum(r[i] * r[j] for r in rows) for j in range(size)] + [sum(r[i] * g for r, g in zip(rows, goals))] for i in range(size)]
    for i in range(size):
        most = max(range(i, size), key=lambda k: abs(grid[k][i]))
        grid[i], grid[most] = grid[most], grid[i]
        if abs(grid[i][i]) < 1e-12:
            return None
        for k in range(size):
            if k != i:
                share = grid[k][i] / grid[i][i]
                grid[k] = [a - share * b for a, b in zip(grid[k], grid[i])]
    return [grid[i][size] / grid[i][i] for i in range(size)]


def _place(points):
    """The best way from a place on the form to a place in the picture, for these pairs."""
    rows, goals = [], []
    for (x, y), (u, v) in points:
        a, b, c, d = x / 600, y / 600, u / 1000, v / 1000  # numbers near 1 keep the sum exact
        rows += [[a, b, 1, 0, 0, 0, -c * a, -c * b], [0, 0, 0, a, b, 1, -d * a, -d * b]]
        goals += [c, d]
    return _solve(rows, goals)


def _fit(points):
    """Tries many small groups of pairs and keeps the one that most other pairs agree with, so that a misread word does no harm."""
    if len(points) < 12:
        return None
    pick, best = random.Random(1), []
    for _ in range(250):
        how = _place(pick.sample(points, 4))
        if how:
            agree = [pair for pair in points if _off(how, pair) <= CLOSE]
            best = max(best, agree, key=len)
    if len(best) < max(12, len(points) // 2):
        return None
    how = _place(best)
    return _place([pair for pair in points if _off(how, pair) <= CLOSE])


def _off(how, pair):
    return max(abs(m - n) for m, n in zip(_there(how, *pair[0]), pair[1]))


def _there(how, x, y):
    a, b = x / 600, y / 600
    under = how[6] * a + how[7] * b + 1
    return 1000 * (how[0] * a + how[1] * b + how[2]) / under, 1000 * (how[3] * a + how[4] * b + how[5]) / under


def _even_light(picture):
    """Takes out shadows and grey paper: the lightest part around each place becomes white."""
    small = picture.resize((max(1, picture.width // 16), max(1, picture.height // 16)), Image.Resampling.BOX)
    paper = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(3)).resize(picture.size, Image.Resampling.BICUBIC)
    return ImageOps.autocontrast(ImageChops.subtract(picture, paper, 1, 255), cutoff=(0.5, 0))


def _lay_over_form(picture):
    """Gives which page it is, the page as if it was never tilted, its words, and the upright picture. Tries the four sides."""
    if picture.width < 1800:
        picture = picture.resize((picture.width * 2, picture.height * 2), Image.Resampling.BICUBIC)
    words = ""
    for turn in (0, 90, 270, 180):
        turned = picture.rotate(turn, expand=True)
        lines = second_reader.lines(turned)
        words = "\n".join(" ".join(word[0] for word in line) for line in lines)
        found = {name: _fixed_points(lines, printed) for name, printed in _printed_words().items()}
        name = max(found, key=lambda key: len(found[key]))
        how = _fit(found[name])
        if how:
            return name, _straight(turned, how, name), words, turned
        if len(lines) > 25 and max(len(points) for points in found.values()) < 30 and _reads_well(words):
            break  # an upright page that is another page
    return None, None, words, picture


def _straight(picture, how, name):
    """Lays the page exactly over the form. Its printed frames show where it really lies. When they are too far away to be found, the
    page is read once more, because the tool finds more words on a page that is almost straight."""
    if not _near(_frames(_flat(picture, how), name)):
        laid = _flat(picture, how)
        pairs = [(place, _there(how, u / DOTS, TALL - v / DOTS)) for place, (u, v) in _fixed_points(second_reader.lines(laid), _printed_words()[name])]
        how = _fit(pairs) or how
    for _ in range(3):
        rows, goals = [], []
        for x, y, right, down in _frames(_flat(picture, how), name):
            a, b = x / 600, y / 600
            if down is not None:  # a line from left to right says how high this place is, and an upright line how far to the right
                d = _there(how, x, y - down)[1] / 1000
                rows.append([0, 0, 0, a, b, 1, -d * a, -d * b])
                goals.append(d)
            if right is not None:
                c = _there(how, x + right, y)[0] / 1000
                rows.append([a, b, 1, 0, 0, 0, -c * a, -c * b])
                goals.append(c)
        better = _solve(rows, goals) if len(rows) > 20 else None
        if not better:
            break
        how = better
    return _flat(picture, how)


def _near(frames):
    return sum(max(abs(right or 0), abs(down or 0)) < 3 for *_, right, down in frames if (right, down) != (None, None)) > 0.8 * len(frames)


def _frames(laid, name):
    """[(x, y, how far to the right, how far down)] for the sides of the large boxes. None when a side is not found."""
    found = []
    for x, y, wide, tall in empty_form()[name].rects:
        if tall > 12:
            found += [(x + wide * part, edge, None, _dark_line(laid, x + wide * part - 20, x + wide * part + 20, edge)) for part in (0.2, 0.8) for edge in (y, y + tall)]
            found += [(edge, y + tall / 2, _dark_line(laid, y + 3, y + tall - 3, edge, upright=True), None) for edge in (x, x + wide)]
    return found


def _dark_line(laid, start, end, edge, upright=False):
    """How far the line is from its place, in points of the page: down, or to the right. None when no line is found."""
    reach = 7
    if upright:
        strip = laid.crop([round(n * DOTS) for n in (edge - reach, TALL - end, edge + reach, TALL - start)]).resize((2 * reach * DOTS, 1), Image.Resampling.BOX)
    else:
        strip = laid.crop([round(n * DOTS) for n in (start, TALL - edge - reach, end, TALL - edge + reach)]).resize((1, 2 * reach * DOTS), Image.Resampling.BOX)
    grey = list(strip.tobytes())
    most = min(range(len(grey)), key=grey.__getitem__)
    return (most + 0.5) / DOTS - reach if grey[most] < sorted(grey)[len(grey) // 2] - 25 else None


def _reads_well(words):
    return sum(word.lower() in words.lower() for word in ("full name", "date of birth", "nationality")) >= 2


def _flat(picture, how):
    tall, wide = TALL, WIDE
    corners = [_there(how, x, tall - y) for x, y in ((0, 0), (0, tall), (wide, tall), (wide, 0))]
    size = (wide * DOTS, tall * DOTS)
    goals = [(0, 0), (0, size[1]), size, (size[0], 0)]
    rows, sums = [], []
    for (u, v), (x, y) in zip(corners, goals):
        rows += [[x / 1000, y / 1000, 1, 0, 0, 0, -u * x / 1e6, -u * y / 1e6], [0, 0, 0, x / 1000, y / 1000, 1, -v * x / 1e6, -v * y / 1e6]]
        sums += [u, v]
    a = _solve(rows, sums)
    return picture.transform(size, Image.Transform.PERSPECTIVE, [a[0] / 1000, a[1] / 1000, a[2], a[3] / 1000, a[4] / 1000, a[5], a[6] / 1e6, a[7] / 1e6],
                             Image.Resampling.BICUBIC, fillcolor=255)


def _cut(picture, box):
    x, y, wide, tall = box
    top = TALL - y - tall
    return picture.crop([round(n * DOTS) for n in (max(x, 0), max(top, 0), min(x + wide, WIDE), min(top + tall, TALL))])


# Reading the boxes


def _is_in(box, x, y):
    left, low, wide, tall = box
    return left <= x <= left + wide and low - 1 <= y <= low + tall


def _far(box, x, y):
    left, low, wide, tall = box
    return max(left - x, x - left - wide, 0) ** 2 + max(low - y, y - low - tall, 0) ** 2


def is_printed_there(name, x, y):
    return any(abs(x - a) < 1 and abs(y - b) < 1 for _, a, b in empty_form()[name].texts)


def places(page):
    """What stands at each place of a page with text: {box: a sign, or the words of the client}, and {box: words that belong to no place, or make no sense there}.
    Such words go with the nearest box, and a person looks at it."""
    boxes, lost = {box: [] for box in empty_form()[page.name].rects}, {}
    for words, x, y in page.texts:
        if is_printed_there(page.name, x, y):
            continue
        box = next((box for box in boxes if _is_in(box, x, y)), None)
        if box and (box[3] > SMALL_BOX or words == "X"):
            boxes[box].append((-y, x, words))
        else:
            lost.setdefault(box or min(boxes, key=lambda one: _far(one, x, y)), []).append(words)
    found = {box: CANNOT_TELL if box in lost else (TICKED if inside else NOT_TICKED) if box[3] < SMALL_BOX else " ".join(words for _, _, words in sorted(inside)) or EMPTY for box, inside in boxes.items()}
    return found, {box: " ".join([*(words for _, _, words in sorted(boxes[box])), *words]) for box, words in lost.items()}


def _ink(picture):
    """How much is drawn, from 0 to 1. The paper itself can be grey or in a shadow, so the lightest part counts as empty."""
    grey = sorted(picture.get_flattened_data() if hasattr(picture, "get_flattened_data") else picture.getdata())
    paper = grey[int(len(grey) * 0.85)] or 1
    return sum(max(0, 0.7 * paper - value) for value in grey) / (paper * len(grey))


def _has_x(page, box):
    x, y, wide, tall = box
    if page.picture is None:
        return any(words == "X" and x <= a <= x + wide and y - 1 <= b <= y + tall for words, a, b in page.texts)
    others = sorted(_ink(_cut(page.picture, (a - 2, b - 2, c + 4, d + 4))) for a, b, c, d in empty_form()[page.name].rects if d < 12)
    empty = others[len(others) // 4]  # most small boxes on a page are empty
    return _ink(_cut(page.picture, (x - 2, y - 2, wide + 4, tall + 4))) > empty * 1.35 + 0.01


def _reads_x(page, box):
    x, y, wide, tall = box
    return any(word.upper() == "X" and x - 4 <= (left + across / 2) / DOTS <= x + wide + 4 and y - 4 <= TALL - (top + down / 2) / DOTS <= y + tall + 4
               for line in page.words() for word, left, top, across, down in line)


def _words_in(page, box, makes_sense=bool):
    x, y, wide, tall = box
    if page.picture is None:
        inside = [(-b, a, words) for words, a, b in page.texts if x <= a <= x + wide and y - 1 <= b <= y + tall]
        return " ".join(words for _, _, words in sorted(inside))
    part = _cut(page.picture, (x + 3, y + 2.5, wide - 6, tall - 5))
    if _ink(part) < 0.004:
        return ""
    there = sorted((left, word) for line in page.words() for word, left, top, across, down in line
                   if x <= (left + across / 2) / DOTS <= x + wide and y <= TALL - (top + down / 2) / DOTS <= y + tall)
    words = _without_edge(" ".join(word for _, word in there))
    if makes_sense(words):
        return words
    clean = part.point(lambda value: 255 if value > 165 else value)  # leaves out the grain of the paper
    tried = [words] if words else []
    for look in (clean, part.filter(ImageFilter.MedianFilter(3)), ImageOps.autocontrast(part, cutoff=1)):
        words = _without_edge(second_reader.one_line(ImageOps.expand(look, 30, fill=255)))
        if makes_sense(words):
            return words
        tried.append(words)
    return tried[0]


def _without_edge(words):
    """The edge of a box can look like a sign before or after the words."""
    return re.sub(r"^[^\w£]+|[^\w)]+$", "", words)


def letters(words):
    """Only letters and numbers, all small."""
    return "".join(re.findall(r"[^\W_]", words)).casefold()


def same_words(one, other):
    """Capital letters, spaces and commas do not count."""
    return letters(one) == letters(other)


def one_of(ticks):
    """The one ticked choice. None when no box or more than one box is ticked."""
    chosen = [name for name, ticked in ticks.items() if ticked]
    return chosen[0] if len(chosen) == 1 else None


def amount(words):
    """5,000 as a number. None when it is not clearly one number."""
    found = re.fullmatch(r"£?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.00)?\s*(?:pounds)?", (words or "").strip(), re.IGNORECASE)
    return int(found.group(1).replace(",", "")) if found else None


def a_date(words):
    """A full date. A mark beside it, such as the edge of the box, does no harm."""
    found = re.search(r"(?<!\d)(\d{1,2} [A-Za-z]{3,9} \d{4}|\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d\d-\d\d)(?!\d)", " ".join((words or "").split()))
    for look in ("%d %B %Y", "%d %b %Y", "%d/%m/%Y", "%Y-%m-%d") if found else ():
        try:
            return f"{datetime.strptime(found.group(), look):%Y-%m-%d}"
        except ValueError:
            pass
    return None


def ni_number(words):
    found = re.fullmatch(r"([A-Z]{2})(\d\d)(\d\d)(\d\d)([A-D])", re.sub(r"[\s.-]", "", (words or "").upper()))
    return " ".join(found.groups()) if found else None


def tax_year(words):
    found = re.fullmatch(r"(20\d\d)\s*(?:to|/|-|–)\s*(?:20)?(\d\d)", (words or "").strip())
    return f"{found.group(1)} to 20{found.group(2)}" if found else None


SENSE = {"first_amount": amount, "ni_number": ni_number, "tax_year": tax_year, "letters_to": lambda words: " ".join(words.split()) or None}


def read_boxes(paper):
    """Every part of the form that this tool reads. unclear holds what is written in a box when it makes no sense there."""
    first, last = paper.pages[FIRST], paper.pages[LAST]
    read, unclear = {}, {}
    for key, choices in ONE_OF.items():
        ticks = {name: _has_x(first, _box_of(FIRST, label, small=True)) for label, name in choices.items()}
        if first.picture and sum(ticks.values()) > 1:  # a line beside a box can look like ink. An X that is also read as a letter is sure
            ticks = {name: _reads_x(first, _box_of(FIRST, label, small=True)) for label, name in choices.items() if ticks[name]}
            ticks = ticks if any(ticks.values()) else dict.fromkeys(choices.values(), True)
        read[key] = one_of(ticks)
        if sum(ticks.values()) > 1:
            unclear[key] = " and ".join(name for name, ticked in ticks.items() if ticked)
    for key, (name, label) in WORDS.items():
        words = _words_in(paper.pages[name], _box_of(name, label), SENSE[key])
        read[key] = SENSE[key](words)
        if words and read[key] is None:
            unclear[key] = words
    for key in YES_NO:
        read[key] = "Yes" if _has_x(last, _box_of(LAST, sentence_of(key), small=True)) else "No"
    read["signatures"] = []
    for row in range(4):
        if not _is_signed(last, _box_of(LAST, "Signature", row=row)):
            continue
        name = _words_in(last, _box_of(LAST, "Name", row=row))
        date = _words_in(last, _box_of(LAST, "Date", row=row), a_date)
        read["signatures"].append({"name": name, "signed_on": a_date(date)})
        if not name or date and not a_date(date):
            unclear["signed_on" if name else "signed_by"] = date or "a signature without a name"
    if not paper.is_picture:
        lost = {name: places(page)[1] for name, page in paper.pages.items()}
        for key in (*ONE_OF, *WORDS, *YES_NO, "signed_by", "signed_on"):
            words = " ".join(lost[name][box] for name, box in _boxes_of(key) if box in lost[name])
            if words:
                unclear[key] = words
    return read | {"unclear": unclear}


def _is_signed(page, box):
    if page.picture is None:
        return bool(_words_in(page, box))
    x, y, wide, tall = box
    return _ink(_cut(page.picture, (x + 4, y + 4, wide - 8, tall - 8))) > 0.012


def needed_parts(read, client):
    """Only the parts that this product and client type need, with the names of fields.json. The rest is not kept."""
    signed = [row for row in read["signatures"] if row["signed_on"]]  # without a date it does not count as signed
    isa, with_number = client["product"] == ISA, client["product"] != ACCOUNT
    keep = lambda key, needed: read[key] if needed else None  # noqa: E731
    return {"first_kind": read["first_kind"], "first_amount": read["first_amount"], "option": read["option"],
            "signed_by": ", ".join(row["name"] for row in signed) or None, "signed_on": max((row["signed_on"] for row in signed), default=None),
            "tax_year": keep("tax_year", isa), "old_enough": keep("old_enough", isa), "lives_in_uk": keep("lives_in_uk", isa), "within_limit": keep("within_limit", isa),
            "no_ni_number": keep("no_ni_number", with_number), "own_money": keep("own_money", client["client_type"] == "Company"),
            "letters_to": read["letters_to"], "ni_number": keep("ni_number", with_number)}
