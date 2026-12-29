"""The page "Please check": the paper on the left, the values on the right, and why it needs a person."""
from html import escape

from app import files, note_page
from app.added_page import GROUP_F, HIDDEN
from app.pages import day, shown, table
from app.papers import CLIENT_TYPES, PRODUCTS, TYPES
from app.changes import KINDS, WAYS
from app.saving import CHANGE_PAPER, CHANGES, FORM, NOTE
from app.texts import say

CHOICES = {"client_type": CLIENT_TYPES, "product": PRODUCTS, "prefers": ("Email", "Phone", "Letter"), "how_met": ("In person", "Remote"), "regulated": ("Yes", "No")}
DATES = {"date_of_birth", "issue_date", "expiry_date", "director_since"}


def box_name(person, key):
    return f"value|{person or ''}|{key}"


def typed(sent):
    """The boxes of the form as {(person or nothing, name of the detail): text}."""
    found = {}
    for name, text in sent.items():
        if name.startswith("value|"):
            person, _, key = name.removeprefix("value|").rpartition("|")
            found[person or None, key] = str(text)
    for name, text in sent.items():  # typed beside two readings. It counts more than a reading that was clicked before
        if name.startswith("typed|") and str(text).strip():
            person, _, key = name.removeprefix("typed|").rpartition("|")
            found[person or None, key] = str(text)
    return found


def listed(items, changes=""):
    if not items and changes:
        return changes
    if not items:
        return "<p>Nothing waits for a person.</p>\n"
    return changes + ("<h2>Papers</h2>\n" if changes else "") + table(["Paper", "Type", "Added", "Why it needs a person"], [
        [f'<a href="/added/{one["id"]}">{escape(one["name"])}</a>', escape(one["reading"]["type"]), f'<span class="nowrap">{day(one["added_at"])}</span>, by {escape(one["who"])}',
         "<br>".join(map(escape, [*one["failed"], *_reply_due(one)]))] for one in items], "Please check")


def _reply_due(item):
    """The day on which the reply is due, for an email whose client is not clear. Its task is not saved yet, so it stands in no other list."""
    note = item["reading"].get("note") or {}
    return [] if note.get("kept") else [f"{one['what']}. Due {day(one['due'])}" for one in note.get("tasks", ()) if one["what"] == say("task_reply", how="email") and one["due"]]


def body(item, reading, failed, twins, sees_wealth, may_decide, different=False, ways=(), way=None, held=None, fields=None, hints="", decider="New Business", rest=""):
    """ways: how the person may know that the client asked for a change. held: the contact details that we have now.
    rest: the boxes of a scanned form that the part behind "New clients" reads.
    reading: with what the person typed so far. failed: the checks that are not true."""
    address = f'/added/{item["id"]}'
    picture = item["file"] and files.KINDS[files.kind_of(item["name"])].startswith("image/")
    note = reading.get("note")
    paper = f'<h2>What was typed</h2><blockquote>{escape(note["text"] if note else reading["typed"])}</blockquote>' if not item["file"] else f'<img src="{address}/file" alt="The paper {escape(item["name"])}">' if picture else f'<iframe src="{address}/file" title="The paper {escape(item["name"])}"></iframe>'
    why = '<h2>Why it needs a person</h2>\n<ul class="why">' + "".join(f"<li>{escape(one)}</li>\n" for one in failed) + "</ul>\n"
    links = "".join(f'<li><a href="/clients/{client}">{escape(name)} ({client})</a></li>\n' for client, name in twins)
    if not may_decide:
        return f'<div class="sides"><div class="paper">{paper}</div>\n<div>{why}<p>{decider} decides about this paper.</p></div></div>\n'
    if twins:
        same = "".join(f'<button formaction="{address}/same-person" name="same" value="{client}" formnovalidate class="quiet">Same person: {client}</button> ' for client, _ in twins)
        buttons = f'{same}<button name="different" value="yes">Different person</button>'
    else:
        buttons = '<button class="confirm">Confirm and save</button>'
    keep = '<input type="hidden" name="different" value="yes">' if different else ""
    return f"""<div class="sides"><div class="paper">{paper}</div>
<div>{hints}{why}{f"<ul>{links}</ul>" if links else ""}
<form method="post" action="{address}/confirm">{keep}
{_kind_and_client(reading)}{_boxes(reading, sees_wealth, held, address)}{rest}{note_page.boxes(note, fields) if note else ""}{_original(item)}{how_you_know(ways, way) if reading["type"] == CHANGE_PAPER else ""}
<p class="buttons">{buttons} <button formaction="{address}/not-used" formnovalidate class="quiet">Not used</button></p>
<p class="note">"Not used" closes this {"paper" if item["file"] else "note"}, and saves nothing of it in the record.</p></form></div></div>
"""


def _original(item):
    """Yes or No for a paper, with what the person said who added it. An email or a note is never an original."""
    if not item["file"] or files.kind_of(item["name"]) == ".eml":
        return ""
    return f'<p><label>Original sent by post {_select("original", ("Yes", "No"), item["original"])}</label></p>\n'


def _kind_and_client(reading):
    if reading["type"] == FORM:
        return f"<p><strong>Type of paper:</strong> {FORM}. It becomes a new client.</p>\n"
    if reading["type"] == NOTE or reading.get("typed"):
        fits = "".join(f' <a href="/clients/{one}">{one}</a>' for one in dict.fromkeys(reading["client"]["several"]))
        return f'<p><label>Client number <input name="client" value="{escape(reading["client"]["client"] or "")}" size="10"></label>{f" It may be:{fits}" if fits else ""}</p>\n'
    kinds = _select("kind", [kind for kind in TYPES if kind != FORM], reading["type"])
    client = (reading["client"] or {}).get("client") or ""
    differences = "".join(f"<li>{escape(name)}: we hold {_as_text(ours)}, the paper shows {_as_text(theirs)}</li>\n" for name, ours, theirs in (reading["client"] or {}).get("differences") or [])
    return (f'<p><label>Type of paper {kinds}</label></p>\n<p><label>Client number <input name="client" value="{escape(client)}" size="10"></label>'
            + (f' <a href="/clients/{escape(client)}">Open the client</a>' if client else "") + "</p>\n"
            + (f"<p>This differs from our record. Saving the paper does not change it.</p><ul>{differences}</ul>\n" if differences else ""))


def _as_text(value):
    text = str(value)
    return shown(text, "date" if _is_date(text) else "text")


def _is_date(text):
    return len(text) == 10 and text[4] == text[7] == "-" and text.replace("-", "").isdigit()


def _select(name, choices, value):
    options = "".join(f'<option{" selected" if one == value else ""}>{escape(one)}</option>' for one in ("", *choices))
    return f'<select name="{escape(name)}">{options}</select>'


def how_you_know(ways, chosen=None):
    """The three ways. One that is not possible for this request is switched off."""
    choices = "".join(f'<label class="choice"><input type="radio" name="way" value="{way}" required{"" if way in ways else " disabled"}{" checked" if way == chosen else ""}> {escape(say(way))}</label>\n' for way in WAYS)
    return f"""<fieldset><legend>How do you know that the client asked for this?</legend>
{f'<p class="note">{escape(say("unknown_sender"))}</p>' if len(ways) < len(WAYS) else ""}{choices}</fieldset><script src="/static/confirm.js" defer></script>
"""


def waiting_for_the_leader(rows, may_decide, names):
    """The changes that need the team leader, because it is the second one in a short time."""
    if not rows:
        return ""
    lines = []
    for row in rows:
        new = "<br>".join(f"{KINDS[key]}: from {shown(row['held'][key])} to {escape(value)}" for key, value in row["new"].items())
        buttons = f'<form method="post" action="/changes/{row["id"]}"><button name="decision" value="confirm">Confirm</button> <button name="decision" value="no" class="quiet">Do not change</button></form>' if may_decide else "Waits for the team leader"
        paper = f'<br><a href="/added/{row["added_id"]}">Open the paper</a>' if row["added_id"] else ""
        lines.append([f'<a href="/clients/{row["client_id"]}">{escape(names[row["client_id"]])}</a>', new + paper, f'{escape(say(row["way"]))}<br>{escape(row["who"])}, {day(row["asked_on"])}', buttons])
    return f"<h2>Changes for the team leader</h2>\n<p>{escape(say('team_leader_needed'))}</p>\n" + table(["Client", "Change", "How we know", "Decision"], lines, "Changes for the team leader")


def _boxes(reading, sees_wealth, held, address):
    parts = {}
    for n, one in enumerate(reading["values"]):
        parts.setdefault(one["person"], []).append(_box(one, sees_wealth, held, f"{address}/part/{n}"))
    return "".join((f"<h3>{escape(person)}</h3>\n" if person else "") + "".join(boxes) for person, boxes in parts.items())


def _box(one, sees_wealth, held, part):
    if one["key"] in GROUP_F and not sees_wealth:
        return f'<p><strong>{escape(one["name"])}:</strong> {HIDDEN}</p>\n'
    ours = f'<span class="note">We hold now: {shown((held or {}).get(CHANGES[one["key"]]))}</span>' if one["key"] in CHANGES else ""
    if one["second"] is not None and one["value"]:
        return _two_readings(one, ours, part)
    picture = f'<img class="part" src="{part}" alt="The place of {escape(one["name"])} on the paper, larger">' if one.get("spot") else ""  # written by hand, or an amount that was put right
    return f'{picture}<p>{input_for(box_name(one["person"], one["key"]), one)}{ours}{_second(one)}</p>\n'


def _two_readings(one, ours, part):
    """The place on the paper, larger, and both readings beside it. None is chosen, so nobody confirms a wrong one by passing over it."""
    name = one["name"] + (f" of {one['person']}" if one["person"] else "")
    choices = "".join(f'<label class="choice"><input type="radio" name="{escape(box_name(one["person"], one["key"]))}" value="{escape(value)}"> {words}</label>\n' for value, words in
                      [(str(one["value"]), f'{_as_text(one["value"])} <span class="note">read by the AI</span>'), (one["second"], f'{_as_text(one["second"])} <span class="note">read by the second tool</span>'), ("", "The paper does not show it")] if value or words.startswith("The"))
    picture = f'<img class="part" src="{part}" alt="The place of {escape(name)} on the paper, larger">' if one.get("spot") else ""
    nothing = "" if one["second"] else '<span class="note">The second tool found nothing like it.</span>'
    typed = input_for(f'typed|{one["person"] or ""}|{one["key"]}', one | {"name": "Or type it", "value": ""})
    return f'<fieldset class="two"><legend>{escape(one["name"])}: the two readings are different</legend>{picture}\n{choices}{nothing}<p>{typed}</p>{ours}</fieldset>\n'


def input_for(name, one):
    value = str(one["value"] or "")
    if one["key"] in CHOICES:
        field = _select(name, CHOICES[one["key"]], value)
    else:
        field = f'<input name="{escape(name)}" value="{escape(day(value) if one["key"] in DATES and _is_date(value) else value)}">'
    return f'<label>{escape(one["name"])} {field}</label>'


def _second(one):
    if one["second"] is None:
        return f'<span class="note">Taken from: {escape(one["place"])}</span>' if one["place"] else ""
    return '<span class="note unsure">Not read. Please fill it in.</span>'

