"""The Ask box and the answer: the text, how the question was read, and the records behind it."""
from html import escape
from math import ceil
from urllib.parse import quote

from app.computed import FIELDS, NOT_KNOWN
from app.pages import day, facts, message, shown, table
from app.possible import mark
from app.search import PAGE
from app.texts import say


def box(client="", finds=True):
    """The search bar on every page. client: the client whose page is open, because a question without a name is then about this client. finds: this person may find clients."""
    page = f'<input type="hidden" name="page" value="{escape(client)}">' if client else ""
    words = "Find a client or ask a question" if finds else "Ask a question"
    return f"""<form method="post" action="/ask" class="find" role="search"><input name="question" maxlength="500" required autocomplete="off" aria-label="{words}" placeholder="{words}">{page}<button>Ask</button>{'<ul hidden></ul>' if finds else ""}</form>
"""


def hits(rows):
    """The clients under the search bar while a person types."""
    return "".join(f'<li><a href="/clients/{row["client_id"]}">{escape(row["client_name"])} <span>{row["client_id"]}, {escape(mark(row)) or shown(row["product"])}</span></a></li>\n' for row in rows)


def question(text):
    return f'<p class="note">You asked:</p>\n<p><strong>{escape(text)}</strong></p>\n'


def address(part, number):
    """The page of one record. A paper opens as the paper itself."""
    return f"/{part.key}/{quote(number)}" if part.key in ("clients", "papers") else f"/records/{part.key}/{quote(number)}"


def _own_number(found, row):
    """The first cell of a line, with a link to the record. A record that stays in another tool leads to the client."""
    own = row[found.own_id]
    link = address(found.part, own) if not found.part.outside else f"/clients/{quote(row['client_id'])}" if row.get("client_id") else ""
    return f'<a href="{link}">{escape(own)}</a>' if link else shown(own)


def before_search(entry, text, form):
    """The reading, before anything is searched. form: the button "Search", with the boxes to correct the reading."""
    whole = entry["plan"].get("asked_as")
    return (question(entry["question"]) + (f'<p class="note">I read this as: {escape(whole)}</p>\n' if whole else "")
            + f'<p class="message">{escape(say("check_the_reading"))}</p>\n<h2>How I read your question</h2>\n<p>{escape(text)}</p>\n{form}')


def search_button(number):
    """For a question about our rules, where no condition can be corrected."""
    return f'<form method="post" action="/answers/{number}/search"><button>Search</button></form>\n'


def body(entry, answer, page_number, correct=""):
    """correct: the form to correct the reading."""
    whole, by_person = entry["plan"].get("asked_as"), entry["plan"].get("by_person")
    text = question(entry["question"]) + (f'<p class="note">I read this as: {escape(whole)}</p>\n' if whole else "") + (f'<p class="message">{escape(say("reading_corrected"))}</p>\n' if by_person else "") + f'<p class="lines">{escape(answer.text)}</p>\n' + "".join(f'<p class="message">{escape(one)}</p>\n' for one in answer.left_out if one != answer.text)
    if answer.clients:
        text += "".join(f"""<form method="post" action="/ask"><input type="hidden" name="question" value="{escape(entry['question'])}">
<input type="hidden" name="client" value="{row['client_id']}"><button class="quiet">{escape(row['client_name'])}, {row['client_id']}, {escape(mark(row)) or shown(row['product'])}</button></form>
""" for row in answer.clients)
    if answer.result:
        text += _spreadsheet(entry) if entry["plan"].get("spreadsheet") else ""
        text += _rows(entry["id"], answer.result, page_number, correct)
        for result in answer.more:
            text += f"<h2>Also read</h2>\n<p>{escape(result.reading)}</p>\n" + _table(result, result.rows)
        text += "" if entry["plan"].get("spreadsheet") else _spreadsheet(entry)
    elif answer.reading:  # no record, or no search: the person sees why, and can change it
        text += f"<h2>How I read your question</h2>\n<p>{escape(answer.reading)}</p>\n{correct}"
    if answer.rule:
        if answer.result:
            text += f'<h2>What our documents say</h2>\n<p class="lines">{escape(answer.rule["text"])}</p>\n'
        if answer.rule["sources"]:
            text += "<h2>Document</h2>\n<ul>" + "".join(f"<li>{escape(one['document'])}, {escape(one['section'])}</li>" for one in answer.rule["sources"]) + "</ul>\n"
    return text


def _spreadsheet(entry):
    return f'<form method="post" action="/answers/{entry["id"]}/spreadsheet"><button{"" if entry["plan"].get("spreadsheet") else " class=quiet"}>Download as a spreadsheet</button></form>\n'


def _table(found, rows):
    return table([name for _, name, _ in found.columns], [[_own_number(found, row)] + [shown(row[key], kind) for key, _, kind in found.columns[1:]] for row in rows], found.part.name)


def spreadsheets(made):
    """The list for the Head of Compliance and the MLRO."""
    rows = [[escape(one["who"]), day(one["made_at"]), escape(one["question"]), str(one["rows"]), escape(one["result"])] for one in made]
    return "<p>Each spreadsheet that somebody made from an answer. The CRM keeps no copy of the file.</p>\n" + (table(["Who", "When", "Question", "Rows", "Result"], rows, "Spreadsheets") if rows else "<p>None yet.</p>\n")


def _rows(number, found, page_number, correct):
    count, last = len(found.rows), max(1, ceil(len(found.rows) / PAGE))
    page_number = min(max(page_number, 1), last)
    links = [f"<strong>{n}</strong>" if n == page_number else f'<a href="/answers/{number}?page={n}">{n}</a>' for n in range(1, last + 1)]
    return (f"<h2>How I read your question</h2>\n<p>{escape(found.reading)}</p>\n" + (f"<p>{escape(found.notes)}</p>\n" if found.notes else "") + (f"<p>{escape(found.beside)}</p>\n" if found.beside else "") + correct
            + f"<h2>The records behind it</h2>\n<p>{count} record{'' if count == 1 else 's'}</p>\n" + _table(found, found.rows[(page_number - 1) * PAGE:page_number * PAGE])
            + (f'<p>Page {" ".join(links)}</p>\n' if last > 1 else ""))


def record(part, row):
    """One record with every field that this person may see."""
    lines = []
    for field in [*part.fields.values(), *FIELDS.get(part.key, {}).values()]:
        if field.key in row:
            value = shown(row[field.key], field.kind)
            lines.append((field.name, f'<a href="/clients/{value}">{value}</a>' if field.key == "client_id" and row["client_id"] else value))
    return facts(lines) + (message(row[NOT_KNOWN]) if NOT_KNOWN in row else "")
