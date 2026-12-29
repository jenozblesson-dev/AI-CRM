"""Looks a company up in the made-up practice registers and files the note that document 10 asks for. No real company is looked up."""
import io
from dataclasses import dataclass
from pathlib import Path

import openpyxl
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app import files, form
from app.pages import day

FILE = Path(__file__).resolve().parent.parent / "data" / "practice-registers.xlsx"
COMPANY, REGULATOR = "Company register", "Regulator register"
NOT_THERE, ACTIVE = "Not in the register", "Active"
REGULATORS = {"United Kingdom": "UK financial regulator"}  # the name on the register checks of the other clients
NOTE = {COMPANY: "Company register check", REGULATOR: "Regulator register check"}


@dataclass(frozen=True)
class Entry:
    register: str
    name: str
    status: str
    owners: tuple = ()  # ((name, share), ...)
    country: str = ""  # empty when the company is not in the register

    @property
    def owners_in_words(self):
        return ", ".join(f"{name} {share}%" for name, share in self.owners) or None


def look_up(name, register, file=None):
    book = openpyxl.load_workbook(io.BytesIO(files.read(file or FILE, files.REGISTER)), read_only=True, data_only=True)
    try:
        sheet = "Companies" if register == COMPANY else "Regulated firms"
        country, status = next(((country, status) for company, country, status, *_ in book[sheet].iter_rows(min_row=2, values_only=True) if form.same_words(str(company), name)), ("", NOT_THERE))
        owners = tuple((who, share) for company, who, share in book["Owners"].iter_rows(min_row=2, values_only=True) if form.same_words(str(company), name)) if register == COMPANY else ()
    finally:
        book.close()
    return Entry(register, name, status, owners, country)


def note(entry, today):
    """The note as a PDF, the way a person would write it after looking. The AML agent reads it, so its lines begin with the same words as the register checks of the other clients."""
    kept = io.BytesIO()
    page = canvas.Canvas(kept, pagesize=A4, invariant=1)
    page.setTitle(NOTE[entry.register])
    company = entry.register == COMPANY
    lines = [NOTE[entry.register], "", f"{'Company' if company else 'Firm'} {entry.name}"]
    if entry.country:
        lines.append(f"Country {entry.country}" if company else f"Regulator {REGULATORS.get(entry.country, f'Financial regulator, {entry.country}')}")
    lines += [f"Checked on {day(today.isoformat())}", f"{'Status' if company else 'Permission'} {entry.status}"]
    lines += [f"{who} {share}%" for who, share in entry.owners] + ["", "Looked up by the onboarding tool in the made-up practice registers.", "Made-up company and data. Personal project."]
    for place, line in enumerate(lines):
        page.setFont("Helvetica-Bold" if place == 0 else "Helvetica", 16 if place == 0 else 11)
        page.drawString(60, 780 - 22 * place, line)
    page.save()
    return kept.getvalue()


def ownership_problems(people, entry):
    """[(code, words)]: the cases in which it is not clear who owns the money. Entry: what the company register shows."""
    owners = [(who["full_name"], who["share_owned"]) for who in people if who["share_owned"]]
    found, total = [], sum(share for _, share in owners)
    ours = ", ".join(f"{name} {share}%" for name, share in owners) or "no owner"
    if entry.status == NOT_THERE:
        return [("owners:not-there", f"{entry.name} is not in the company register.")]
    if owners and total != 100:
        found.append(("owners:total", f"The shares on the form add up to {total}% and not to 100%: {ours}."))
    if not _same_owners(owners, entry.owners):
        found.append(("owners:register", f"The form and the register show different owners. Form: {ours}. Register: {entry.owners_in_words or 'no owner'}."))
    return found


def _same_owners(ours, theirs):
    return sorted((form.letters(name), share) for name, share in ours) == sorted((form.letters(name), share) for name, share in theirs)
