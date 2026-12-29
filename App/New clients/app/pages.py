"""How the pages are made. The CRM puts its header, its menu and its look around them."""
from html import escape
from pathlib import Path

STATIC = Path(__file__).parent / "static"
PLACES = {"/done-by-the-ai": "Added by the AI", "/record": "Record", "/tests": "Tests", "/please-check": "Please check"}  # the menu of the CRM for our pages. All others stand under "New clients"
MADE_UP = "Made-up company and data. Personal project."
NOT_RECORDED = "Not recorded"
NAMES_OF_DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def page(title, body, views=(), view="", place="New clients"):
    """What stands inside <main> of the CRM. views: the pages of the section. place: the line in the menu of the CRM. section.py makes headers of the title and the place."""
    links = "".join(f'<a href="{address}"{" aria-current=page" if address == view else ""}>{escape(name)}</a>' for address, name in views)
    return f"""<div class="new-clients" data-title="{escape(title)}" data-place="{escape(place)}">
<h1>{escape(title)}</h1>
{f'<nav class="views" aria-label="New clients">{links}</nav>' if links else ""}{body}</div>"""


def table(heading, rows, label=""):
    """The cells in the rows are already safe HTML. A wide list gets a label, and then the keyboard can scroll it."""
    heads = "".join(f'<th scope="col">{escape(h)}</th>' for h in heading)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>\n" for row in rows)
    region = f' tabindex="0" role="region" aria-label="{escape(label)}"' if label else ""
    return f'<div class="wide"{region}><table class="list"><thead><tr>{heads}</tr></thead>\n<tbody>{body}</tbody></table></div>\n'


def facts(rows):
    """Names and values. The values are already safe HTML."""
    return '<dl class="facts">' + "".join(f"<dt>{escape(name)}</dt><dd>{value}</dd>\n" for name, value in rows) + "</dl>\n"


def message(text):
    return f'<p class="message" role="alert">{escape(text)}</p>\n' if text else ""


def leads_form(application, stage_is_open, is_closed, reasons, whys, mistakes):
    """What only the Head of New Business can do with an application. whys and mistakes: empty when a person opened the account."""
    address = f"/applications/{application['application_id']}"
    asked = f"""<fieldset><legend>The tool opened this account alone. Was the AI wrong?</legend>
{choices("why", whys)}{select("mistake", "If the AI was wrong. What kind of mistake?", mistakes)}</fieldset>
""" if whys else ""
    if stage_is_open:
        return f"""<h2>Set this account back</h2>
<form method="post" action="{address}/set-back"><fieldset><legend>Why is it set back to "Not open yet"?</legend>
{choices("reason", reasons)}</fieldset>
{asked}<button class="quiet">Set it back</button></form>
"""
    return "" if is_closed else f"""<details><summary>End this application</summary>
<p>This closes the application with the reason "Did not go ahead". The tool writes no message. You write to the client yourself.</p>
<form method="post" action="{address}/did-not-go-ahead"><button class="quiet">End this application</button></form></details>
"""


def select(name, words, listed):
    """For a list that is needed only sometimes. Nothing is chosen beforehand."""
    options = "".join(f"<option>{escape(one)}</option>" for one in listed)
    return f'<p><label>{words} <select name="{name}"><option value="">Please choose</option>{options}</select></label></p>\n'


def choices(name, listed):
    return "".join(f'<label class="choice"><input type="radio" name="{name}" value="{escape(one)}"> <span>{escape(one)}</span></label>\n' for one in listed)


def portal_button(application_id, row):
    return f"""<form method="post" action="/applications/{application_id}/not-on-the-portal"><input type="hidden" name="type" value="{escape(row["type"])}">
<input type="hidden" name="person_id" value="{escape(row["person_id"] or "")}"><button class="quiet">Do not ask there</button></form>"""


def upper_first(words):
    return words[:1].upper() + words[1:]


def shown(value, kind="text"):
    """One value as safe HTML."""
    return escape(shown_text(value, kind))


def shown_text(value, kind="text"):
    """One value as a person reads it. An empty one is shown as such, and never guessed."""
    if value is None or value == "":
        return NOT_RECORDED
    if kind == "date":
        return day(value)
    if kind == "money":
        return f"{value:,}"
    return str(value)


def weekday(when):
    """A date in the near future, such as Monday 11 January."""
    return f"{NAMES_OF_DAYS[when.weekday()]} {day(when.isoformat()).rpartition(' ')[0]}"


def day(text):
    """2027-01-04 becomes 4 January 2027."""
    year, month, number = text.split("-")
    names = "January February March April May June July August September October November December".split()
    return f"{int(number)} {names[int(month) - 1]} {year}"
