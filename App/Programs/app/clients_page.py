"""The list of clients: ready views, filters, sorting and a preview. The same choice can be made into a spreadsheet."""
from dataclasses import dataclass
from html import escape
from urllib.parse import urlencode

from app.pages import NOT_RECORDED, face, facts, shown
from app.texts import say

FILTERS = ("product", "client_type", "country")
COLUMNS = ("client_name", "client_id", "product", "status", "looked_after_by")
LAST = "last_contact"


@dataclass(frozen=True)
class Choice:
    """What the person chose. Every link of the page keeps it."""
    view: str = ""
    find: str = ""
    filters: tuple = ()  # ((field, value), ...)
    sort: str = ""  # a field, with "-" in front for the other way round
    preview: str = ""

    def link(self, **new):
        now = {"view": self.view, "find": self.find, **dict(self.filters), "sort": self.sort, "preview": ""} | new
        kept = urlencode({key: one for key, one in now.items() if one})
        return "/clients" + (f"?{escape(kept)}" if kept else "")

    def pick(self, rows):
        """The rows that fit the filters, in the order that the person chose."""
        rows = [row for row in rows if all(row.get(key) == value for key, value in self.filters)]
        key = self.sort.lstrip("-")
        return sorted(rows, key=lambda row: str(row.get(key) or "").lower(), reverse=self.sort.startswith("-")) if key else rows

    def in_words(self, name, fields):
        return ", ".join([name, *([f'found with "{self.find}"'] if self.find else []), *(f"{fields[key].name}: {value}" for key, value in self.filters)])


def columns(fields, rows):
    """[(key, name, kind)] of the table and of the spreadsheet."""
    return [(key, fields[key].name, fields[key].kind) for key in COLUMNS] + ([(LAST, "Last contact", "date")] if rows and LAST in rows[0] else [])


def body(choice, views, everyone, rows, fields, notes, preview="", beside=""):
    """views: [(key, name, number of clients or nothing)]. everyone: the rows before the filters, for the choices. rows: what is shown. notes: {client ID: words for a mark}. All rows hold only what this person may see."""
    tabs = "".join(f'<a href="{Choice(view=key).link()}"{" aria-current=page" if key == choice.view else ""}>{escape(name)}{f" <span>{count}</span>" if count is not None else ""}</a>' for key, name, count in views)
    boxes = "".join(_filter(key, fields[key].name, sorted({row[key] for row in everyone if row.get(key)}), dict(choice.filters).get(key)) for key in FILTERS)
    hidden = "".join(f'<input type="hidden" name="{key}" value="{escape(value)}">' for key, value in (("view", choice.view), ("sort", choice.sort)) if value)
    find = f'<label>Name, number, phone or email<input type="search" name="find" value="{escape(choice.find)}"></label>'
    return f"""<nav class="views" aria-label="Views">{tabs}</nav>
<form method="get" action="/clients" class="bar">{find}{boxes}{hidden}<button>Show</button></form>
{beside}{f"<p>{escape(say('no_record_fits'))}</p>" if not rows else _table(choice, rows, fields, notes, preview)}
"""


def _filter(key, name, values, chosen):
    options = "".join(f'<option{" selected" if one == chosen else ""}>{escape(one)}</option>' for one in values)
    return f'<label>{escape(name)}<select name="{key}"><option value="">All</option>{options}</select></label>'


def _table(choice, rows, fields, notes, preview):
    listed = columns(fields, rows)
    heads = ""
    for key, name, _ in listed:
        now, down = choice.sort.lstrip("-") == key, choice.sort.startswith("-")
        heads += f'<th scope="col"{f" aria-sort={chr(34)}{"descending" if down else "ascending"}{chr(34)}" if now else ""}><a href="{choice.link(sort=f"-{key}" if now and not down else key)}">{escape(name)}</a>{(" ↓" if down else " ↑") if now else ""}</th>'
    lines = ""
    for row in rows:
        client = row["client_id"]
        mark = f' <span class="tag late">{escape(notes[client])}</span>' if client in notes else ""
        cells = "".join(f'<td data-name="{escape(name)}">{f"<span class={chr(34)}named{chr(34)}>{face(row[key])}<a href={chr(34)}/clients/{client}{chr(34)}><strong>{escape(row[key])}</strong></a></span>" if key == "client_name" else f"<span>{shown(row.get(key), kind) if row.get(key) else "None" if key == LAST else NOT_RECORDED}{mark if key == "status" else ""}</span>"}</td>' for key, name, kind in listed)
        lines += f'<tr>{cells}<td data-name=""><a href="{choice.link(preview=client)}#preview" aria-label="Preview of {escape(row["client_name"])}">Preview</a></td></tr>\n'
    form = "".join(f'<input type="hidden" name="{key}" value="{escape(value)}">' for key, value in (("view", choice.view), ("find", choice.find), ("sort", choice.sort), *choice.filters) if value)
    count = f"{len(rows)} client{'' if len(rows) == 1 else 's'}"
    return f"""<div class="top"><p>{count}</p><form method="post" action="/clients/spreadsheet">{form}<button class="quiet">Make a spreadsheet of this list</button></form></div>
<div class="{"beside" if preview else ""}"><div class="wide" tabindex="0" role="region" aria-label="Clients"><table class="list stack"><thead><tr>{heads}<th scope="col"><span class="unseen">Preview</span></th></tr></thead>
<tbody>{lines}</tbody></table></div>{preview}</div>
"""


def preview(choice, client, fields, last):
    """A short look at one client. last: (day, words) of the last contact, or nothing."""
    rows = [(fields[key].name, shown(client[key], fields[key].kind)) for key in ("phone", "email", "prefers", "product") if key in client]
    rows += [("Last contact", f'{shown(last[0], "date")}: {escape(last[1])}')] if last else []
    return f"""<aside class="box mist" id="preview" aria-label="Preview"><h2>{escape(client["client_name"])}</h2><p>{client["client_id"]}, {shown(client["client_type"])}</p>{facts(rows, "key")}
<p class="buttons"><a class="button" href="/clients/{client["client_id"]}">Open the client</a> <a class="button quiet" href="{choice.link()}">Close</a></p></aside>"""
