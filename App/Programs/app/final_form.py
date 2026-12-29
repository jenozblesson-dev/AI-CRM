"""The check of the form of the final sets (section 10, "The final test of version 1", point 8). It is one file that runs by itself where the sets are kept:

    python final_form.py <the folder with final-answers.xlsx and papers>

It needs openpyxl, and pypdf to look for text in the PDFs. It asks no AI model and opens no data of the CRM. It names only the file, sheet, column and number that does not fit, and never shows a value.
The final test reads the sets with the same code, so a wording that it does not know stops the test before the first item.
"""
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import openpyxl

FILE, FOLDER = "final-answers.xlsx", "papers"
COLUMNS = {
    "Questions": ["No.", "Asked by", "Question", "Source", "Right records", "Right number", "Right answer in words", "Document", "Counts or adds up?"],
    "Papers": ["No.", "File", "Kind", "How it looks", "Type of paper", "Client", "Person", "What should happen", "Failed check", "Why", "Missing on the form"],
    "Paper details": ["Paper", "Person", "Detail", "Right value"],
    "Notes": ["No.", "Kind", "Typed by", "From", "Subject", "Text", "Page open", "Client", "How", "Direction", "Reason", "Reason also right", "Tasks", "Signs", "What should happen", "Why"]}
NUMBERS = {"Questions": ("FQ", 15), "Papers": ("FP", 10), "Notes": ("FN", 10)}  # {sheet: (letters, how many)}
PDF, SCAN, PHOTO, NOTE, EMAIL = "PDF with text", "Scan", "Phone photo", "Note", "Email"
KINDS = {"Papers": {PDF: 5, SCAN: 3, PHOTO: 2}, "Notes": {NOTE: 6, EMAIL: 4}}
FORM, FORMS = "Application form", 3  # at least so many papers are application forms
SAVED, WAITS, CONFIRMS, NOTHING_SAVED = "Saved alone", "Please check", "A person confirms", "Nothing is saved"
BY_HAND = ("filled in by hand", "written by hand")
LOOKS = (PDF, "black and white, low detail", "blurred", "clearly tilted", "crumpled and dark", "dark", "faded", *BY_HAND, "folded, with a coffee stain", "grey with specks", "seen from an angle", "shadow on one side",
         "sideways", "slightly tilted")
TYPES = ("Passport", "Driving licence", "Birth certificate", "Proof of address", "Certificate of incorporation", "List of directors", "List of owners", "Company register check", "Regulator register check", "Trust deed",
         "Permission form", "Power of attorney", "Change of details", "Letter", "Source of wealth evidence", FORM, "Something else")
REASONS = ("Portal sign-in", "Account value", "Yearly statement", "Paper statements", "Change of details", "Withdrawal", "Transfer", "Charge", "Product question", "Waiting for us", "Message from us", "Other")
LAUNDERING = "Money laundering"
SIGNS = ("Complaint", "Danger", "Support", LAUNDERING)
DETAILS = ("address", "amount", "client_name", "client_type", "company", "country", "date_of_birth", "director_since", "email", "expiry_date", "full_name", "how_met", "issue_date", "job", "main_contact", "may_speak",
           "nationality", "old_address", "phone", "prefers", "product", "regulated", "role", "share_owned", "source_of_wealth", "trust")
STAFF = ("newjoiner", "service", "newbusiness", "amlanalyst", "senioraml", "mlro", "analyst", "marketing", "admin", "handler1", "handler2", "teamleader", "complaints", "headservice", "headcompliance", "dpo",
         "clientcare", "headnewbusiness", "payments", "headfinance")
MESSAGES = (  # the fixed answers of the Ask box. # stands for any number, because rules.json holds it
    "I can't find this in the records you can open.", "No record that you can open fits this search.", "Which client do you mean?",
    "AML information is not shown here. If you need it, phone the Money Laundering Reporting Officer on extension #.",
    "This payment is on hold. The reason is not shown here. Do not mention it to the client. Ask the Money Laundering Reporting Officer by phone before you write.",
    "You can ask about company documents and connected tools here. Client records are not open to your team.",
    "You can look at one client at a time. Please type the full name or the client number.")
CHECKS = range(1, 7)  # the save checks of section 8
OUR_OWN = "Client records"
CLIENT, PERSON = r"FW[12]\d{3}", r"FW[12]\d{3}-\d"
SEVERAL = rf"{CLIENT}( or {CLIENT})*"
MONTHS = "January February March April May June July August September October November December".split()


class Form:
    """Reads the folder. problems: what does not fit, each as a sentence without a value. counts: the rows of each set."""
    def __init__(self, folder):
        self.folder, self.problems, self.counts, self.sheets = Path(folder), [], {}, {}
        try:
            book = openpyxl.load_workbook(self.folder / FILE, data_only=True)
        except FileNotFoundError:
            self.problems.append(f"{FILE} is not in this folder.")
            return
        except Exception:  # the words of the error could hold a part of the file
            self.problems.append(f"{FILE} cannot be opened as an Excel file.")
            return
        for name in ("About", *COLUMNS):
            if name not in book.sheetnames:
                self.problems.append(f'{FILE}: the sheet "{name}" is missing.')
        if len(set(book.sheetnames) - {"About", *COLUMNS}):
            self.problems.append(f"{FILE} has a sheet that the test does not know.")
        for name, columns in COLUMNS.items():
            if name in book.sheetnames:
                self.sheets[name] = self._rows(name, columns, list(book[name].iter_rows(values_only=True)))
        book.close()
        if len(self.sheets) < len(COLUMNS):
            return
        for name, check in (("Questions", self._question), ("Papers", self._paper), ("Notes", self._note)):
            self._numbers(name)
            for row in self.sheets[name]:
                check(row)
            for kind, count in KINDS.get(name, {}).items():
                there = sum(row["Kind"] == kind for row in self.sheets[name])
                if there != count:
                    self.problems.append(f'{FILE}, sheet "{name}": {there} rows have the kind "{kind}" and not {count}.')
        self._all_papers()

    # The parts of a sheet

    def _rows(self, name, columns, rows):
        headings = list(rows[0]) if rows else []
        while headings and headings[-1] is None:
            headings.pop()
        for column in columns:
            if column not in headings:
                self.problems.append(f'{FILE}, sheet "{name}": the column "{column}" is missing.')
        for n, heading in enumerate(headings, 1):
            if heading not in columns or heading in headings[:n - 1]:
                self.problems.append(f'{FILE}, sheet "{name}": the heading of column {n} is not known, or stands there twice.')
        found = []
        for n, row in enumerate(rows[1:], 2):
            if any(value is not None for value in row):
                one = dict.fromkeys(columns) | dict(zip(headings, row)) | {"_row": n}
                found.append(one)
                if any(value is not None for value in row[len(headings):]):
                    self.problems.append(f'{FILE}, sheet "{name}", row {n}: something stands beside the last column.')
                for column, value in one.items():
                    if isinstance(value, str) and (value != value.strip() or not value):
                        self._wrong(name, one, column, "has an empty space at the start or the end")
        return found

    def _where(self, name, row):
        number = str(row.get("No.") or row.get("Paper") or "")
        letters = "FP" if name == "Paper details" else NUMBERS[name][0]
        return f"number {number}, row {row['_row']}" if re.fullmatch(rf"{letters}\d\d", number) else f"row {row['_row']}"  # another text could be a value in the wrong column

    def _wrong(self, name, row, column, why):
        self.problems.append(f'{FILE}, sheet "{name}", column "{column}", {self._where(name, row)}: {why}.')

    def _numbers(self, name):
        letters, count = NUMBERS[name]
        rows, right = self.sheets[name], [f"{letters}{n:02}" for n in range(1, count + 1)]
        self.counts[name] = len(rows)
        if len(rows) != count:
            self.problems.append(f'{FILE}, sheet "{name}" has {len(rows)} rows and not {count}.')
        for row in rows:
            if row["No."] not in right:
                self._wrong(name, row, "No.", f"is none of {right[0]} to {right[-1]}")
        there = Counter(str(row["No."]) for row in rows)
        for number in right:
            if there[number] != 1:
                self.problems.append(f'{FILE}, sheet "{name}": the number {number} {"is missing" if not there[number] else "stands there more than once"}.')

    def _one_of(self, name, row, column, known, may_be_empty=False):
        value = row[column]
        if value is None:
            if not may_be_empty:
                self._wrong(name, row, column, "is empty")
        elif value not in known:
            self._wrong(name, row, column, "has a wording that the test does not know")

    def _text(self, name, row, column, pattern=r"(?s).+", may_be_empty=False):
        value = row[column]
        if value is None:
            if not may_be_empty:
                self._wrong(name, row, column, "is empty")
        elif not isinstance(value, str):
            self._wrong(name, row, column, "is no text")
        elif not re.fullmatch(pattern, value):
            self._wrong(name, row, column, "is not written in the way that the test can read")

    def _empty(self, name, row, *columns):
        for column in columns:
            if row[column] is not None:
                self._wrong(name, row, column, "must be empty here")

    # The three sets

    def _question(self, row):
        name = "Questions"
        self._one_of(name, row, "Asked by", STAFF)
        self._one_of(name, row, "Source", (OUR_OWN,))
        self._one_of(name, row, "Counts or adds up?", ("Yes", "No"))
        self._text(name, row, "Question")
        self._text(name, row, "Right records", r"[A-Z]+\d+(-\d+)?(, ?[A-Z]+\d+(-\d+)?)*", True)
        self._empty(name, row, "Document")
        number = row["Right number"]
        if number is not None and (isinstance(number, bool) or not isinstance(number, (int, float))):
            self._wrong(name, row, "Right number", "is no number")
        self._text(name, row, "Right answer in words")
        if row["Right records"] is None and number is None:  # then the words are compared letter by letter
            if row["Right answer in words"] and re.sub(r"\d+", "#", str(row["Right answer in words"])) not in MESSAGES:
                self._wrong(name, row, "Right answer in words", "is none of the fixed messages, and there is no right record and no right number")

    def _paper(self, row):
        name, is_pdf = "Papers", row["Kind"] == PDF
        self._one_of(name, row, "Kind", KINDS[name])
        self._one_of(name, row, "How it looks", LOOKS)
        self._one_of(name, row, "Type of paper", TYPES)
        self._one_of(name, row, "What should happen", (SAVED, WAITS, CONFIRMS) if is_pdf else (WAITS, CONFIRMS))
        self._text(name, row, "File", r"[^/\\:]+\.(pdf|jpg|jpeg|png)")
        self._text(name, row, "Client", rf"New|None|{CLIENT}")
        self._text(name, row, "Person", PERSON, True)
        self._text(name, row, "Missing on the form", may_be_empty=True)
        if is_pdf != (row["How it looks"] == PDF):
            self._wrong(name, row, "How it looks", "does not go with the kind")
        if (row["Client"] == "New") != (row["Type of paper"] == FORM):
            self._wrong(name, row, "Client", "does not go with the type of paper")
        if row["Person"] and row["Client"] and not str(row["Person"]).startswith(f"{row['Client']}-"):
            self._wrong(name, row, "Person", "does not go with the client")
        failed = row["Failed check"]
        if failed is not None and (isinstance(failed, bool) or failed not in CHECKS):
            self._wrong(name, row, "Failed check", "is none of the numbers 1 to 6")
        if row["What should happen"] == WAITS and is_pdf and failed is None:
            self._wrong(name, row, "Failed check", "is empty")
        if row["What should happen"] == SAVED:
            self._empty(name, row, "Failed check")

    def _all_papers(self):
        papers, details = self.sheets["Papers"], self.sheets["Paper details"]
        self.counts["Paper details"] = len(details)
        forms, by_hand = sum(row["Type of paper"] == FORM for row in papers), sum(row["How it looks"] in BY_HAND for row in papers)
        if forms < FORMS:
            self.problems.append(f'{FILE}, sheet "Papers": {forms} rows are an application form, and at least {FORMS} are needed.')
        if by_hand != 1:
            self.problems.append(f'{FILE}, sheet "Papers": {by_hand} rows are filled in by hand and not 1.')
        numbers, seen = {row["No."] for row in papers}, set()
        for row in details:
            if row["Paper"] not in numbers:
                self._wrong("Paper details", row, "Paper", 'is no number of the sheet "Papers"')
            self._one_of("Paper details", row, "Detail", DETAILS)
            self._text("Paper details", row, "Person", may_be_empty=True)
            self._text("Paper details", row, "Right value")
            if (key := (row["Paper"], row["Person"], row["Detail"])) in seen:
                self._wrong("Paper details", row, "Detail", "stands there twice for this paper and person")
            seen.add(key)
        for row in papers:
            if row["Type of paper"] != "Something else" and row["No."] not in {one["Paper"] for one in details}:
                self._wrong("Papers", row, "No.", 'has no row in the sheet "Paper details"')
        self._files(papers)

    def _files(self, papers):
        folder = self.folder / FOLDER
        there = {file.name for file in folder.iterdir() if not file.name.startswith(".") and file.name.lower() not in ("thumbs.db", "desktop.ini")} if folder.is_dir() else set()
        self.counts["Files of papers"] = len(there)
        if not folder.is_dir():
            self.problems.append(f'The folder "{FOLDER}" is missing.')
            return
        used = Counter(row["File"] for row in papers)
        for row in papers:
            if row["File"] not in there:
                self._wrong("Papers", row, "File", f'names a file that is not in the folder "{FOLDER}"')
                continue
            if used[row["File"]] > 1:
                self._wrong("Papers", row, "File", "names a file that another row names too")
            if problem := _content(folder / row["File"], row["Kind"]):
                self._wrong("Papers", row, "File", problem)
        if extra := len(there - set(used)):
            self.problems.append(f'The folder "{FOLDER}" has {extra} file{"" if extra == 1 else "s"} that no row names.')

    def _note(self, row):
        name, is_email = "Notes", row["Kind"] == EMAIL
        self._one_of(name, row, "Kind", KINDS[name])
        self._text(name, row, "Text")
        if is_email:
            self._text(name, row, "From", r"[^<>@]+ <[^<>@\s]+@[^<>@\s]+>")
            self._text(name, row, "Subject")
            self._empty(name, row, "Typed by", "Page open")
        else:
            self._one_of(name, row, "Typed by", STAFF)
            self._empty(name, row, "From", "Subject")
        self._text(name, row, "Page open", CLIENT, True)
        self._text(name, row, "Client", rf"None|{SEVERAL}")
        self._one_of(name, row, "Signs", SIGNS, True)
        nothing = row["Signs"] == LAUNDERING
        self._one_of(name, row, "What should happen", (NOTHING_SAVED,) if nothing else (CONFIRMS,))
        self._one_of(name, row, "Reason", REASONS, nothing)
        self._one_of(name, row, "Reason also right", REASONS, True)
        self._one_of(name, row, "How", (EMAIL,) if is_email else ("Phone",), nothing)
        self._one_of(name, row, "Direction", ("From client", "To client"), nothing)
        self._text(name, row, "Tasks", r"\d{4}-\d\d-\d\d: \S[^\n]*(\n\d{4}-\d\d-\d\d: \S[^\n]*)*", True)
        for day in re.findall(r"^(\d{4})-(\d\d)-(\d\d): ", str(row["Tasks"] or ""), re.M):
            try:
                date(*map(int, day))
            except ValueError:
                self._wrong(name, row, "Tasks", "has a day that does not exist")


def _content(file, kind):
    """What does not fit between a file and its kind, or nothing."""
    start = file.read_bytes()[:8]
    is_pdf = start.startswith(b"%PDF")
    if is_pdf != (file.suffix == ".pdf") or not is_pdf and not start.startswith((b"\xff\xd8\xff", b"\x89PNG")):
        return "names a file whose content is not what its ending says"
    if kind == PDF and not is_pdf:
        return "names a picture, and the kind is a PDF with text"
    if not is_pdf:
        return ""
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""  # said once by main()
    try:
        has_text = any((page.extract_text() or "").strip() for page in PdfReader(file).pages)
    except Exception:
        return "names a PDF that cannot be read"
    return "" if has_text == (kind == PDF) else "names a PDF without text, and the kind is a PDF with text" if kind == PDF else "names a PDF with text, and the kind is a scan or photo"


def main(folder):
    form = Form(folder)
    for name, count in form.counts.items():
        print(f"{name}: {count}" + (" rows" if name in COLUMNS else ""))
    try:
        import pypdf  # noqa: F401
    except ImportError:
        print("pypdf is not installed, so the text inside the PDFs was not looked at.")
    for problem in form.problems:
        print(f"- {problem}")
    print("The form fits." if not form.problems else f"Places that do not fit: {len(form.problems)}.")
    return bool(form.problems)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(f"Give the folder with {FILE} and {FOLDER}.")
    sys.exit(main(sys.argv[1]))
