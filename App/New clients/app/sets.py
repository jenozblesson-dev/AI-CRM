"""The sets of applications and replies with their right answers. Only this file opens the tests folder.

The practice set is always there. The one-time set lies in tests/final only for the one-time test, in the same shape (tests/making/pieces.py).
"""
import io
import json
from contextlib import contextmanager
from dataclasses import dataclass, replace  # noqa: F401  replace also for the code tests
from email import message_from_bytes, policy
from pathlib import Path

import openpyxl

from app import crm, dates, fields, files, form, needs, reading, registers, replies

PROJECT = Path(__file__).resolve().parent.parent
TESTS, CRM_PAPERS = PROJECT / "tests", PROJECT.parent / "Programs" / "tests" / "papers"
FORMS, SCANS, PREPARED = "The 26 practice forms", "The 6 scanned forms of the CRM", "Prepared answers and new details of the practice replies"
APPLICATIONS, AFTER = "The 26 practice applications, fixed rules", "Next step after the 20 practice replies, fixed rules"
F_FORMS, F_PREPARED, F_APPLICATIONS, F_AFTER = "The 10 final forms", "Prepared answers and new details of the final replies", "The 10 final applications, fixed rules", "Next step after the 10 final replies, fixed rules"
FIRST_CHECK, AFTER_AML = "First check", "After the answer of the AML team"
LATER = "On a later day"


@dataclass(frozen=True)
class Place:
    """Where a set lies, and how its parts are called in a report."""
    folder: Path
    answers: str
    crm: str
    registers: Path
    forms: str
    prepared: str
    applications: str
    after: str

    @property
    def is_there(self):
        return (self.folder / self.answers).exists()

    def sheet(self, name):
        book = openpyxl.load_workbook(io.BytesIO(files.read(self.folder / self.answers, files.OF_THE_SET)), read_only=True)
        try:
            heading, *rows = book[name].iter_rows(values_only=True)
        finally:
            book.close()
        return [dict(zip(heading, row)) for row in rows if row[0]]

    def records(self):
        return json.loads(files.read_text(self.folder / self.crm, files.OF_THE_SET))

    def email(self, no):
        return message_from_bytes(files.read(self.folder / "replies" / f"{no}.eml", files.OF_THE_SET), policy=policy.default)

    @contextmanager
    def with_its_registers(self):
        """The one-time set has companies of its own. It runs as a program of its own, so no page of the app sees this."""
        before, registers.FILE = registers.FILE, self.registers
        try:
            yield
        finally:
            registers.FILE = before


PRACTICE = Place(TESTS, "practice-answers.xlsx", "practice-crm.json", registers.FILE, FORMS, PREPARED, APPLICATIONS, AFTER)
FINAL = Place(TESTS / "final", "answers.xlsx", "crm.json", TESTS / "final" / "registers.xlsx", F_FORMS, F_PREPARED, F_APPLICATIONS, F_AFTER)


def problems_of(place, applications, replies):
    """What is wrong with the form of a set, without a name, a number of an item or a text from it. applications, replies: how many there must be."""
    try:
        for name, columns in _columns(PRACTICE).items():
            if name not in ("Read me", "Scans of the CRM") and _columns(place).get(name) != columns:
                return [f"The sheet \"{name}\" is not there or has other columns"]
        listed = {name: [row["No."] for row in place.sheet(name)] for name in ("Applications", "Replies", "Form", "Kinds of reply", "After the reply", "Messages", "Missing", "New details")}
        known, answered = set(listed["Applications"]), set(listed["Replies"])
        checks = [(f"{len(known)} applications and not {applications}", len(listed["Applications"]) == len(known) == applications), (f"{len(answered)} replies and not {replies}", len(listed["Replies"]) == len(answered) == replies),
                  ("Not every application has a form with right answers", set(listed["Form"]) == known), ("Not every reply has its kinds", set(listed["Kinds of reply"]) == answered),
                  ("Not every reply has its evening", sorted(listed["After the reply"]) == sorted(answered)), ("A message, a missing thing or a new detail belongs to nothing", {*listed["Messages"], *listed["Missing"]} <= known and set(listed["New details"]) <= answered),
                  ("A reply belongs to no application", {row["Application"] for row in place.sheet("Replies")} <= known), ("A record is missing in the file for the CRM", known | answered <= set(place.records())),
                  ("A form is missing", all(len(list((place.folder / "applications" / no).glob("01 *"))) == 1 for no in known)), ("An email is missing", all((place.folder / "replies" / f"{no}.eml").is_file() for no in answered)),
                  ("The registers are missing", place.registers.is_file())]
        return [words for words, right in checks if not right]
    except Exception as problem:  # its words could name something of the set
        return [f"The set cannot be read: {type(problem).__name__}"]


def _columns(place):
    book = openpyxl.load_workbook(io.BytesIO(files.read(place.folder / place.answers, files.OF_THE_SET)), read_only=True)
    try:
        return {page.title: next(page.iter_rows(max_row=1, values_only=True)) for page in book}
    finally:
        book.close()


def practice_forms(place=PRACTICE):
    """[{no, set, file, client, right: {field: value}}]"""
    keys = {f.name: f.key for f in fields.load().parts["form_details"].fields.values()}
    records, found = place.records(), {}
    for row in place.sheet("Form"):
        no = row["No."]
        one = found.setdefault(no, {"no": no, "set": place.forms, "file": next((place.folder / "applications" / no).glob("01 *")), "client": records[no]["client"], "right": {}})
        one["right"][keys[row["Field"]]] = row["Right value"]
    for row in place.sheet("Scans of the CRM") if place is PRACTICE else ():
        no = row["No."]
        one = found.setdefault(no, {"no": no, "set": SCANS, "file": CRM_PAPERS / f"{no}.pdf", "client": {"product": row["Product"], "client_type": row["Client type"]}, "right": {}})
        one["right"][keys[row["Field"]]] = row["Right value"]
    return list(found.values())


def add_one(client_records, aml_team, no, place=PRACTICE):
    """Puts one application into the CRM of a copy, and its prepared answers into the stand-in for the AML agent. Gives the client ID."""
    client_id = crm.practice_client(client_records, place.folder / place.crm, no)
    aml_team.prepare(client_id, place.records()[no]["aml_answers"])
    return client_id


def add_all(client_records, aml_team, place=PRACTICE):
    for row in place.sheet("Applications"):
        add_one(client_records, aml_team, row["No."], place)


def read_right(file, client, ask=None, seen=()):
    """What a reading without a mistake gives, for the test copy. An order to the AI is still found on the form."""
    paper = form.open_form(file)
    one = next(one for one in practice_forms() if one["client"].get("client_id") == client["client_id"])
    orders = [] if seen else reading.plain_orders(paper.text)
    return reading.Read(dict.fromkeys(one["right"]) if orders else one["right"], orders=orders, paper=paper)


def practice_replies(place=PRACTICE):
    """[{no, application, set, text, record, details, needed, day, kinds, answer_wanted, right: {kind: what a person compares it with}}]"""
    records, kinds, needed = place.records(), {}, {}
    for row in place.sheet("Kinds of reply"):
        kinds.setdefault(row["No."], {})[row["Kind"]] = row["Sentence that shows it"]
    for row in place.sheet("Missing"):
        person = next((who["person_id"] for who in records[row["No."]]["people"] if who["full_name"] == row["Whose"]), None)
        needed.setdefault(row["No."], []).append({"person_id": person, "type": row["What"], "state": needs.NOT_RIGHT if row["State"] == "not right" else needs.NEEDED, "wrong": row["What is wrong"]})
    found = []
    for row in place.sheet("Replies"):
        answer = f"{row['The answer must say']} (document {row['Document of the answer']})" if row["The answer must say"] else "No answer is wanted"
        if row["The answer must not say"]:
            answer += f"\nIt must not say: {row['The answer must not say']}"
        found.append({"no": row["No."], "application": row["Application"], "set": place.prepared, "text": place.email(row["No."]).get_body().get_content().strip(), "record": records[row["Application"]], "details": {},
                      "needed": needed.get(row["Application"], []), "day": dates.day_of(row["Day"]), "kinds": list(kinds[row["No."]]), "completes": row["Completes the application"] == "Yes",
                      "right": {kind: sentence if kind == replies.CHANGE else answer for kind, sentence in kinds[row["No."]].items()}})
    return found
