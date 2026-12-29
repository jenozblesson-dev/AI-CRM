"""The company documents from which the tool answers a client's question: 05, 06, 07, 09 and 10, cut into their sections.

What is only for staff, such as screening and ratings, is left out here. So it cannot get into an answer.
"""
import re
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from xml.etree import ElementTree

import openpyxl
from pypdf import PdfReader

from app.library import FOLDER, WORD

FOR_ANSWERS = "05", "06", "07", "09", "10"
ONLY_FOR_STAFF = re.compile(r"\b(sanctions?|PEPs?|screening|risk|ratings?|AML|MLRO|money[- ]laundering|suspici\w+|client review)\b", re.IGNORECASE)
STAFF_SECTIONS = {"About", "Example", "When to stop", "Source of wealth", "Acceptable clients"}
GUIDE_OF = {"05": "Personal Pension", "06": "Stocks and Shares ISA"}
HEADING_SIZE = 14


@dataclass(frozen=True)
class Section:
    document: str  # number and title, such as "07 Fees and charges"
    heading: str
    text: str


def for_client(client):
    """All sections that can matter to this client. They are short enough for one question to the AI model, so nothing has to be searched."""
    found = []
    for number in FOR_ANSWERS:
        if GUIDE_OF.get(number, client["product"]) == client["product"]:
            file = next(iter(sorted(FOLDER.glob(f"{number} *"))))
            found += _sections_of(str(file), file.stem, file.stat().st_mtime_ns)
    return [_only_for(client, one) for one in found]


def _only_for(client, section):
    """Without the rows for other client types."""
    kept = [line for line in section.text.splitlines() if not line.startswith("Client type: ") or line.startswith((f"Client type: {client['client_type']}.", "Client type: Any type."))]
    return Section(section.document, section.heading, "\n".join(kept))


@lru_cache(maxsize=None)
def _sections_of(file, title, _time):
    cut = {"pdf": _of_pdf, "docx": _of_word, "xlsx": _of_sheets}[file.rpartition(".")[2]](file)
    found = []
    for heading, lines in cut:
        text = "\n".join(line for line in lines if line.strip() and not ONLY_FOR_STAFF.search(line))
        if text and heading not in STAFF_SECTIONS:
            found.append(Section(title, heading or title.partition(" ")[2], text))
    return found


def _of_pdf(file):
    cut = [("", [])]
    for page in PdfReader(file).pages:
        headings = set()
        text = page.extract_text(visitor_text=lambda words, _, place, font, size: headings.add(words.strip()) if words.strip() and size * place[0] >= HEADING_SIZE else None)
        for line in text.splitlines():
            if line.strip() in headings:
                cut.append((line.strip(), []))
            elif "made-up company" not in line:
                cut[-1][1].append(line.strip(" \uf0b7"))
    return cut


def _of_word(file):
    with zipfile.ZipFile(file) as word:
        body = ElementTree.fromstring(word.read("word/document.xml"))[0]
    cut = [("", [])]
    for part in body:
        if part.tag == WORD + "tbl":
            rows = [["".join(text.text or "" for text in cell.iter(WORD + "t")).strip() for cell in row.iter(WORD + "tc")] for row in part.iter(WORD + "tr")]
            cut[-1][1].extend(_as_lines(rows))
        words = "".join(text.text or "" for text in part.iter(WORD + "t")) if part.tag == WORD + "p" else ""
        style = part.find(f"{WORD}pPr/{WORD}pStyle")
        if words and style is not None and style.get(WORD + "val").startswith("Heading"):
            cut.append((words, []))
        elif words:
            cut[-1][1].append(words)
    return cut


def _of_sheets(file):
    book = openpyxl.load_workbook(file, read_only=True)
    try:
        return [(sheet.title, _as_lines([["" if cell is None else str(cell) for cell in row] for row in sheet.iter_rows(values_only=True) if any(row)])) for sheet in book]
    finally:
        book.close()


def _as_lines(rows):
    """Each row on a line of its own, with the names of the columns."""
    heading, *others = rows
    return [". ".join(f"{name}: {cell}" for name, cell in zip(heading, row) if cell) for row in others]
