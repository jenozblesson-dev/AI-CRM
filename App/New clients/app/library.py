"""Looks if the company documents still have the versions that rules.json was made from. The versions are read in the same way as in the AML agent."""
import re
import zipfile
from datetime import date
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

import openpyxl
from pypdf import PdfReader

from app import rules, texts

FOLDER = Path(__file__).resolve().parent.parent.parent / "Shared" / "Library"
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def problems(today: date):
    """One sentence for each document that is missing or has another version. Nothing is sent, closed or opened until there is none."""
    found = []
    for number, version in rules.load()["documents"].items():
        file = next(iter(sorted(FOLDER.glob(f"{number} *"))), None)
        now = _version(str(file), number, file.stat().st_mtime_ns) if file else None
        if now != version:
            found.append(texts.write("document_changed", today, number=number, version=now) if now else texts.write("document_missing", today, number=number))
    return found


@lru_cache(maxsize=200)
def _version(file, number, _time):
    """The version that a document gives for itself, or None. Each file is read once, until it changes."""
    if file.endswith(".xlsx"):
        book = openpyxl.load_workbook(file, read_only=True)
        try:
            return next((str(row[1]) for row in book["About"].iter_rows(values_only=True) if row[0] == "Version"), None)
        finally:
            book.close()
    if file.endswith(".docx"):
        with zipfile.ZipFile(file) as word:
            root = ElementTree.fromstring(word.read("word/document.xml"))
        for row in root.iter(WORD + "tr"):
            cells = ["".join(text.text or "" for text in cell.iter(WORD + "t")).strip() for cell in row.iter(WORD + "tc")]
            if cells[0] == number:
                return cells[1]
        return None
    found = re.search(rf"\b{number}\s+(\d+)\s+\d{{1,2}} [A-Z][a-z]+ \d{{4}}", PdfReader(file).pages[0].extract_text())
    return found.group(1) if found else None
