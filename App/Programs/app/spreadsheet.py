"""An answer as an Excel file. The CRM keeps no copy: only who made it, the question and the number of rows."""
import io
import re
from dataclasses import dataclass

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.pages import shown_text
from app.texts import say

TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SHEET = r"(?:an?|the|one)? ?(?:excel )?(?:spreadsheet|excel file|excel sheet|excel|xlsx)"
IN_FRONT = re.compile(rf"^\W*(?:(?:please|can you|could you|i need|i want|i would like|give me|make me|make|create|export|show me|send me|prepare) )*{SHEET}(?: (?:of|with|for|showing|that shows|listing|about))?\b[ :]*", re.I)
AT_THE_END = re.compile(rf",? ?\b(?:as|in|into|to) {SHEET}\b", re.I)
IN_THE_FILE = 60  # the widest column, in characters


def asked_for(question):
    """The question without the words about a spreadsheet, or nothing when it does not ask for one."""
    if found := IN_FRONT.match(question):
        rest = question[found.end():].strip()
        return f"List {rest}" if rest else None
    rest = AT_THE_END.sub("", question).strip()
    return rest if rest != question.strip() and rest else None


def file(results, facts):
    """results: what was found, each on a sheet of its own. facts: the first lines, [(name, value)]."""
    book = Workbook()
    book.remove(book.active)
    for result in results:
        sheet = book.create_sheet(re.sub(r"[\[\]:*?/\\]", " ", result.part.name)[:31])
        for name, value in [*facts, ("How it was read", " ".join(filter(None, (result.reading, result.notes)))), ("Number of rows", len(result.rows))]:
            sheet.append([name, value])
            sheet.cell(sheet.max_row, 1).font = Font(bold=True)
        sheet.append([])
        columns = list(result.columns)
        if any("client_id" in row for row in result.rows) and "client_id" not in [key for key, _, _ in columns]:
            columns.insert(0, ("client_id", "Client ID", "text"))
        sheet.append([name for _, name, _ in columns])
        heading = sheet.max_row
        for cell in sheet[heading]:
            cell.font = Font(bold=True)
        for row in result.rows:
            sheet.append([_value(row.get(key), kind) for key, _, kind in columns])
        for cells in sheet.iter_rows():
            for cell in cells:
                if cell.data_type == "f":  # words that begin with "=" stay words, and are never worked out
                    cell.data_type = "s"
        for n in range(1, len(columns) + 1):
            widest = max(len(str(sheet.cell(line, n).value or "")) for line in range(heading, sheet.max_row + 1))
            sheet.column_dimensions[get_column_letter(n)].width = min(max(widest, len("How it was read")) + 2, IN_THE_FILE)
        sheet.freeze_panes = sheet.cell(heading + 1, 1)
    kept = io.BytesIO()
    book.save(kept)
    return kept.getvalue()


def _value(value, kind):
    return value if kind in ("money", "number") and isinstance(value, (int, float)) else shown_text(value, kind)


@dataclass
class Listed:
    """A list of the screen, in the shape of a search result."""
    part: object
    columns: list
    rows: list
    reading: str
    notes: str = ""


class Made:
    """Which spreadsheets were made or refused."""
    def __init__(self, database):
        self.database = database
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS spreadsheets (id INTEGER PRIMARY KEY, who TEXT, made_at TEXT, question TEXT, aml INTEGER, rows INTEGER, result TEXT)")

    def add(self, account, now, question, aml, rows, result):
        with self.database.change() as db:
            db.execute("INSERT INTO spreadsheets (who, made_at, question, aml, rows, result) VALUES (?, ?, ?, ?, ?, ?)", (account["person"], now, question, int(aml), rows, result))

    def all(self, reads_aml):
        """The newest first. Only the MLRO reads a question about AML information."""
        with self.database.change() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM spreadsheets ORDER BY id DESC")]
        return [row | ({} if reads_aml or not row["aml"] else {"question": say("hidden_aml_question")}) for row in rows]
