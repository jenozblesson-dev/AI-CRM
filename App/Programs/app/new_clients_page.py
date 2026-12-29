"""The section "New clients": the people whose account is not open yet, and the page to type one in by hand."""
from html import escape

from app.changes import KINDS, WAYS
from app.check_page import CHOICES, how_you_know
from app.pages import day, face, message, shown, table
from app.possible import HEAD, mark
from app.texts import say

MOST = 6  # people on the form
WHOLE = (("The application", ("client_type", "client_name", "product", "amount", "source_of_wealth", "how_met", "regulated")), ("How to reach the client", ("main_contact", "phone", "email", "prefers")))
PERSON = ("full_name", "date_of_birth", "address", "country", "nationality", "job", "role", "share_owned")
HELP = {"client_name": "Only for a company or a trust", "regulated": "Only for a company", "role": "Only for a company or a trust", "share_owned": "Only for the owner of a company"}


def body(rows):
    """rows: the possible clients, as this person may see them."""
    lines = [[f'<span class="named">{face(row["client_name"])}<a href="/clients/{row["client_id"]}"><strong>{escape(row["client_name"])}</strong></a></span>', row["client_id"], shown(row["client_type"]), shown(row["product"]), escape(mark(row))] for row in rows]
    return ('<div class="top"><p>People and companies whose account is not open yet. They are not in the list of clients.</p><a class="button" href="/new-clients/new">Type in a new client</a></div>\n'
            + (table(["Name", "Client ID", "Type", "Product", "Status"], lines, "New clients") if lines else "<p>Nobody at the moment.</p>\n"))


def waiting(tasks, most=None):
    """What waits for New Business. tasks: as the part gives them, or None when it does not answer. most: only so many, for Home."""
    if tasks is None:
        return message(say("new_clients_not_reached"))
    if not tasks and most:
        return ""
    lines = ""
    for one in tasks[:most]:
        address = one.get("address") or ""
        words = escape(one.get("words") or "") + (f' <span class="note">and {int(one["more"])} more</span>' if one.get("more") else "")
        name = f'<strong>{escape(one["client_name"])}</strong>, {escape(one.get("client_id") or "")}<br>' if one.get("client_name") else ""
        late = ' <span class="tag late">Late</span>' if one.get("late") else ""
        due = f'<br><span class="note">Due: {day(one["due_on"])}</span>' if one.get("due_on") else ""
        lines += f'<li>{name}{f"<a href={chr(34)}{escape(address)}{chr(34)}>{words}</a>" if address.startswith("/new-clients/") else words}{late}{due}</li>\n'
    more = f'<p><a href="/tasks">All {len(tasks)}</a></p>' if most and len(tasks) > most else ""
    return f'<section class="box"><h2>New clients: needs you</h2>{f"<ul class={chr(34)}items{chr(34)}>{lines}</ul>" if lines else "<p>Nothing at the moment.</p>"}{more}</section>\n'


# The second view on four pages of the CRM. It leads to the part
READS_ITS_RECORD = {"Head of Compliance"}
VIEWS = {"/check": ("Papers and notes", (("New clients", "/new-clients/please-check"),)), "/by-ai": ("Papers and notes", (("New clients", "/new-clients/done-by-the-ai"),)),
         "/record": ("The CRM", (("New clients", "/new-clients/record"), ("Done by the AI in New clients", "/new-clients/done-by-the-ai")))}


def views(here, job):
    name, others = VIEWS[here]
    others += (("Tests of New clients", "/new-clients/tests"),) if job == HEAD and here == "/by-ai" else ()
    return f'<nav class="views" aria-label="Views"><a href="{here}" aria-current="page">{name}</a>' + "".join(f'<a href="{address}">{words}</a>' for words, address in others) + "</nav>\n"


def prepared(rows, names, fields):
    """New contact details and names from emails about an application. New Business decides, and says how we know it."""
    text = ""
    for one in rows:
        field = fields.parts["people" if one["person_id"] else "clients"].fields[one["detail"]]
        how = how_you_know(WAYS) if one["detail"] in KINDS else ""
        text += f"""<section class="box"><h3><a href="/clients/{one["client_id"]}">{escape(names.get(one["client_id"], one["client_id"]))}</a>: {escape(field.name)}</h3>
<p>We hold now: {shown(one["old"])}</p><form method="post" action="/prepared/{one["id"]}" class="boxes"><p><label>New value <input name="new" value="{escape(one["new"])}" required></label></p>
{how}<p class="buttons"><button name="do" value="confirm" class="confirm">Confirm</button> <button name="do" value="no" class="quiet" formnovalidate>Not used</button></p></form></section>
"""
    return f"<h2>New details from possible clients</h2>\n{text}" if text else ""


def rest(answer, sent):
    """What the part needs from the same form, such as the first payment. sent: what the person typed before. A box that they left open is not in it. choices: the only words that fit. Two readings that differ stand beside each other, and none is chosen."""
    if not answer.get("ready"):
        return f'<p class="note">{escape(say("rest_of_form_follows"))}</p>\n'
    text = ""
    for one in answer.get("values", ()):
        name, readings = escape(f'rest|{one["key"]}'), [str(value) for value in one.get("readings") or () if value not in (None, "")]
        value = sent.get(one["key"], readings[0] if len(set(readings)) == 1 else "")
        found = f' <span class="note">Read: {escape(" or ".join(dict.fromkeys(readings)))}</span>' if len(set(readings)) > 1 else ""
        address = one.get("picture") or ""
        picture = f'<img class="part" src="{escape(address)}" alt="The place of {escape(one["name"])} on the paper, larger">' if address.startswith("/new-clients/") else ""
        box = f'<input name="{name}" value="{escape(value)}">'
        if choices := one.get("choices"):
            box = f'<select name="{name}">' + "".join(f'<option{" selected" if str(choice) == value else ""}>{escape(str(choice))}</option>' for choice in ("", *choices)) + "</select>"
        empty = f'<label class="choice"><input type="checkbox" name="{escape(f"empty|{one['key']}")}" value="Yes"{" checked" if sent.get(one["key"]) == "" else ""}> It is empty on the form</label>'
        text += f'{picture}<p><label>{escape(one["name"])} {box}</label>{found} {empty}</p>\n'
    return f"<h3>For the application</h3>\n{text}" if text else ""


def typed(sent):
    """The boxes of the form: (the client, [each person of whom something was typed])."""
    people = [{key: sent.get(f"{n}|{key}", "").strip() for key in PERSON} for n in range(1, MOST + 1)]
    return {key: sent.get(key, "").strip() for _, keys in WHOLE for key in keys}, [one for one in people if any(one.values())]


def form(fields, sent=(), problems=(), twins=()):
    """sent: what the person typed before. twins: clients that may be the same person."""
    sent, clients, people = dict(sent), fields.parts["clients"].fields, fields.parts["people"].fields

    def box(name, field, choices=()):
        value, note = sent.get(name, ""), f' <span class="note">{HELP[field.key]}</span>' if field.key in HELP else ""
        if choices:
            options = "".join(f'<option{" selected" if one == value else ""}>{escape(one)}</option>' for one in choices)
            return f'<p><label>{escape(field.name)}{note} <select name="{name}"><option value="">Choose</option>{options}</select></label></p>\n'
        kind = "date" if field.kind == "date" else "text"
        return f'<p><label>{escape(field.name)}{note} <input type="{kind}" name="{name}" value="{escape(value)}"></label></p>\n'
    parts = "".join(f"<h2>{name}</h2>\n" + "".join(box(key, clients[key], CHOICES.get(key, ())) for key in keys) for name, keys in WHOLE)
    for n in range(1, MOST + 1):
        boxes = "".join(box(f"{n}|{key}", people[key], people[key].choices or ()) for key in PERSON)
        is_open = n == 1 or any(sent.get(f"{n}|{key}") for key in PERSON)
        parts += f'<details class="box"{" open" if is_open else ""}><summary>{"First person" if n == 1 else f"Person {n}"}</summary>{boxes}</details>\n'
    links = "".join(f'<li><a href="/clients/{client}">{escape(name)} ({client})</a></li>\n' for client, name in twins)
    button = '<button name="different" value="yes">Different person, add the client</button>' if twins else "<button>Add the client</button>"
    return f"""{"".join(message(one) for one in problems)}{f"<ul>{links}</ul>" if links else ""}
<form method="post" action="/new-clients/new" class="boxes"><p>Use this when somebody applies without our form. The client gets the same checks, and still has to send the signed form.</p>
{parts}<p class="buttons">{button} <a class="button quiet" href="/new-clients">Cancel</a></p></form>
"""
