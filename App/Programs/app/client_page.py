"""The page of one client. On the left who it is, in the middle what to know and everything that happened, on the right what belongs to the client.
Every part comes from records.find, so it holds only what this person may see."""
from html import escape

from app import note_page, reply_page, support_page
from app.changes import KINDS, WAYS
from app.check_page import how_you_know, input_for
from app.pages import card, facts, message, shown
from app.possible import mark
from app.records import Hidden
from app.rules import TODAY, days_before
from app.texts import say
from app.updates import NAMES

ON_THE_CARD = ("client_id", "client_name", "client_type", "status")
KEY = ("looked_after_by", "phone", "email", "prefers", "product", "amount", "client_since")  # the others stand under "Show all details"
KINDS_SHOWN = {"Contacts": ("contacts",), "Payments": ("withdrawals", "transfers", "charges"), "Papers": ("papers",), "Changes": ("address_changes", "changes"), "Other tools": ("updates",)}
LATEST = 3  # activities on the Overview
SINCE = ((31, "Last month"), (92, "Last quarter"), (366, "Last year"))  # days


def _rows(records, part, access, client_id):
    try:
        return records.find(part, access, client_id=client_id)
    except Hidden:
        return None


def body(records, access, client, not_confirmed=(), may_confirm=False, problems=(), twins=(), change=None, support=None, before="", attention="", complaint="", tasks=None, replies=(), show="", open_part="", advisers=(), pinned=None, practice=False, updates=()):
    """before, attention and complaint: the summary, what needs attention and the open complaint, as text of the page. tasks: {"rows", "may"}, the open tasks and those that this person may change.
    replies: the numbers of the contacts that this person can answer. show: only one kind of activity. support: {"warnings", "waiting", "may", "sent"} for the parts about support and permissions.
    advisers: the names to choose from, for the team leader. pinned: the number of the contact that stands on top.
    practice: the client came through New clients, and its checks and accounts are still practice answers.
    change: the texts of a change by hand that was refused, or an empty dict. Nothing for people who may not change contact details."""
    client_id = client["client_id"]
    listed = records.fields.parts
    parts = {part: _rows(records, part, access, client_id) for part in listed if part not in ("clients", "ai_saves", "suggestions")}
    if mark(client) and access.possible != "all":  # no box says "none" about papers that this person may not know of
        parts |= {"papers": None, "withdrawals": None, "transfers": None}
    parts["updates"] = updates or None  # from the complaints agent and the portal, only what this person may know
    writes, form = change is not None, next((row["paper_id"] for row in parts["papers"] or [] if row["type"] == "Application form"), None)
    top = support_page.warnings(support["warnings"]) if parts["permissions"] is not None else ""
    top += _not_confirmed(client_id, not_confirmed, may_confirm, problems, twins, form)
    if writes:
        top += _form("note", "New note", note_page.box(client_id)) + _form("meeting", "New meeting", note_page.meeting_box(client_id)) + _form("task", "New task", note_page.task_form(client_id)) + _change(client, parts["people"], change)
    events = _events(parts, replies, writes and client_id)
    top_entry = next((one for one in events if one["number"] == pinned), None) if pinned else None
    pin = f'<section class="box pin"><h2>Pinned</h2>{_event(top_entry | {"pinned": True})}</section>\n' if top_entry else ""
    overview = before + attention + pin + (_coming_up(tasks, client_id, writes) if tasks is not None else "")
    overview += f'<section class="box"><h2>Latest activities</h2>{"".join(_event(one, False) for one in events[:LATEST]) or "<p>Nothing yet.</p>"}<p><a href="/clients/{client_id}?part=activities" data-shows="activities">Show all activities</a></p></section>\n'
    if parts["permissions"] is not None:
        overview += '<section class="box"><h2>Who may speak for this client</h2>\n' + support_page.permissions(parts["permissions"], support["may"]) + "</section>\n"
    if parts["support_notes"] is not None:
        overview += '<section class="box"><h2 id="support">Support needed</h2>\n' + support_page.notes(client_id, parts["support_notes"], support["waiting"], support["may"], support["sent"]) + "</section>\n"
    names = {row["person_id"]: row["full_name"] for row in parts["people"] or []}
    return f"""{f'<p><a href="/new-clients">New clients</a>. <a href="/new-clients/client/{client_id}">Open the application</a></p>' if mark(client) else '<p><a href="/clients">All clients</a></p>'}
{f'<p class="note">{say("new_clients_practice")}</p>' if practice else ""}
<div class="client"><div>{_who(client, writes)}{_key(records, client, parts["contacts"], writes, advisers)}</div>
<div>{_views(client_id, "activities" if show or open_part == "activities" else "overview")}
{top}<div data-part="overview" id="overview">
{overview}</div>
<div data-part="activities" id="activities"><h2 id="timeline" class="unseen">Timeline</h2>
{pin}{_filter(client_id, show, parts)}{_look()}<div id="lines">{_by_month(events if not show else [one for one in events if one["part"] in KINDS_SHOWN[show]])}</div></div></div>
<aside aria-label="What belongs to the client">{complaint}{_payments(parts)}{_people(listed["people"], parts["people"])}{_papers(parts, names, writes)}</aside></div>
<p class="note">{say('not_in_other_tools')}</p>
"""


# On the left

def _who(client, writes):
    buttons = "".join(f'<a class="button{" line" if place != "note" else ""}" href="#{place}" data-opens="#{place}">{name}</a>' for place, name in (("note", "Note"), ("task", "Task"), ("meeting", "Meeting"), ("add", "File")))
    return f"""<section class="green"><h1>{escape(client["client_name"])}</h1><p>{client["client_id"]}, {shown(client["client_type"])}, {escape(mark(client)) or shown(client["status"])}</p>{f'<div class="acts">{buttons}</div>' if writes else ""}</section>
"""


def _key(records, client, contacts, writes, advisers):
    fields = records.fields.parts["clients"].fields

    def value(key):
        copy = f' <button class="link" data-copy="{escape(client[key])}" hidden aria-label="Copy: {escape(fields[key].name)}">Copy</button>' if key in ("phone", "email") and client[key] else ""
        return fields[key].name, shown(client[key], fields[key].kind).replace("@", "<wbr>@") + copy  # a long email address breaks there, and not inside a word
    last = [("Last contact", shown(max((row["date"] for row in contacts), default=None), "date"))] if contacts is not None else []
    options = "".join(f'<option{" selected" if one == client.get("looked_after_by") else ""}>{escape(one)}</option>' for one in advisers)
    give = f'<details><summary>Give the client to somebody else</summary><form method="post" action="/clients/{client["client_id"]}/adviser"><p><label>Looked after by <select name="adviser">{options}</select></label></p><p><button class="quiet">Save</button></p></form></details>' if advisers else ""
    more = [value(key) for key in fields if key in client and key not in (*ON_THE_CARD, *KEY)]
    return ('<section class="box"><h2>Key information</h2>' + facts(last + [value(key) for key in KEY if key in client], "key")
            + give + ('<p><a href="#details" data-opens="#details">Change contact details</a></p>\n' if writes else "")
            + (f"<details><summary>Show all details</summary>{facts(more, 'key')}</details>" if more else "") + "</section>\n")


# In the middle

def _views(client_id, now):
    return '<nav class="views big" aria-label="Parts of this page">' + "".join(f'<a href="/clients/{client_id}{"?part=activities" if key == "activities" else ""}" data-shows="{key}"{" aria-current=true" if key == now else ""}>{name}</a>' for key, name in (("overview", "Overview"), ("activities", "Activities"))) + "</nav>\n"


def _form(place, name, form, is_open=False):
    return f'<details class="box forms" id="{place}"{" open" if is_open else ""}><summary>{name}</summary>{form}</details>\n'


def _change(client, people, sent):
    """The form to change contact details by hand."""
    whose = "".join(f'<option value="{row["person_id"]}"{" selected" if row["person_id"] == sent.get("person") else ""}>{escape(row["full_name"])}</option>' for row in people)
    boxes = "".join(f'<p><label>New {name.lower()} <input name="{key}" value="{escape(sent.get(key, ""))}"></label></p>\n' for key, name in KINDS.items())
    return message(sent.get("problem", "")) + _form("details", "Change contact details", f"""
<form method="post" action="/clients/{client["client_id"]}/contact-details" class="boxes"><p>Fill in only what changes.</p>
<p><label>Whose address? <select name="person">{whose}</select></label></p>
{boxes}{how_you_know(WAYS, sent.get("way"))}<p><button class="confirm">Confirm the change</button></p></form>
""", bool(sent))


def _not_confirmed(client_id, rows, may_confirm, problems, twins, form):
    """The details that the AI read from a scan. New Business compares them with the picture."""
    if not rows:
        return ""
    text = f'<p class="message">Not confirmed yet: {len(rows)} details of this client were read from a scan or photo.</p>\n'
    if not may_confirm:
        return text
    boxes = ""
    for n, row in enumerate(rows):
        boxes += f'<h3>{escape(row["person"])}</h3>\n' if row["person"] and row["person"] != rows[n - 1]["person"] else ""
        boxes += f'<p>{input_for(f"detail|{row['number']}", row)} <span class="note">Not confirmed yet. On the paper: {escape(row["place"]) or "no line found"}</span></p>\n'
    button = '<button name="different" value="yes">Different person</button>' if twins else "<button>Confirm these details</button>"
    links = "".join(f'<li><a href="/clients/{client}">{escape(name)} ({client})</a></li>\n' for client, name in twins)
    return (text + "".join(message(one) for one in problems) + (f"<ul>{links}</ul>\n" if links else "") + f"""<details class="box"{" open" if problems else ""}><summary>Compare them with the form, and confirm</summary>
<p><a href="/papers/{form}" target="_blank" rel="noopener">Open the form in a new window</a></p>
<div class="sides"><div class="paper"><iframe src="/papers/{form}" title="The application form"></iframe></div>
<form method="post" action="/clients/{client_id}/confirm" class="boxes">{boxes}<p>{button}</p></form></div></details>
""")


def _coming_up(tasks, client_id, writes):
    lines = "".join(f'<li><div class="top"><div><strong>{escape(row["what"])}</strong>{" <span class=\"tag late\">Late</span>" if row["due"] and row["due"] < TODAY.isoformat() else ""}<br><span class="note">Due: {note_page.due_day(row)}. {escape(row["owner"])}</span></div>'
                    + (f'<form method="post" action="/tasks/{row["task_id"]}"><input type="hidden" name="back" value="{client_id}"><button name="do" value="done" class="quiet" aria-label="Done: {escape(row["what"])}">Done</button></form>' if row["task_id"] in tasks["may"] else "") + "</div></li>\n" for row in tasks["rows"])
    add = '<p><a href="#task" data-opens="#task">Add a task</a></p>' if writes else ""
    return f'<section class="box"><h2>Coming up</h2>{f"<ul class=\"items\">{lines}</ul>" if lines else "<p>No open task.</p>"}{add}</section>\n'


def _filter(client, show, parts):
    links = [("", "All"), *((one, one) for one, kinds in KINDS_SHOWN.items() if any(parts[kind] is not None for kind in kinds))]
    return '<nav class="views" aria-label="Kind of activity">' + "".join(f'<a href="/clients/{client}?part=activities{f"&amp;show={one}" if one else ""}#timeline"{" aria-current=true" if one == show else ""}>{name}</a>' for one, name in links) + "</nav>\n"


def _look():
    """Words and time. Only with the script, because it hides lines that are on the page already."""
    since = "".join(f'<option value="{days_before(count)}">{name}</option>' for count, name in SINCE)
    return f'<div class="look" hidden><input type="search" aria-label="Search the activities" placeholder="Search the activities"><select aria-label="Time"><option value="">Any time</option>{since}</select></div>\n<p id="none" hidden>Nothing fits. Try other words, or "All" and "Any time".</p>\n'


def _by_month(events):
    text, month = "", None
    for one in events:
        if one["day"][:7] != month:
            month = one["day"][:7]
            text += f'<h3 class="month">{shown(one["day"], "date").split(" ", 1)[1]}</h3>\n'
        text += _event(one)
    return text or "<p>Nothing yet.</p>\n"


def _event(one, whole=True):
    """One activity. whole: with the button to answer it."""
    about = f'<span class="tag">{one["about"]}</span>' if one["about"] else ""
    late = ' <span class="tag late">Call back missed</span>' if one.get("missed") else ""
    reply = reply_page.button(one["number"]) if whole and one.get("reply") else ""
    if whole and one.get("pins"):
        off = one.get("pinned")
        reply += f'<form method="post" action="/clients/{one["pins"]}/pin"><button class="link" name="contact" value="{"" if off else one["number"]}">{"Take the pin off" if off else "Pin to the top"}</button></form>'
    foot = f'<span class="note">{one["foot"]}</span>' if one["foot"] else ""
    return f'<article class="event" data-day="{one["day"]}"><div class="head"><strong>{one["what"]}</strong>{about}{late}<time datetime="{one["day"]}">{shown(one["day"], "date")}</time></div>{f"<p>{one["words"]}</p>" if one["words"] else ""}{f"<div class=\"top\">{foot}{reply}</div>" if foot or reply else ""}</article>\n'


def _pounds(value):
    return f"{shown(value, 'money')} pounds"


def _paid(row):
    if row["status"] == "On hold":
        return "On hold. Reason not shown."
    return f'{_pounds(row["amount_paid"])} paid on {shown(row["date_paid"], "date")}.' if row["date_paid"] else f'{escape(row["status"])}.'


def _finished(row):
    return f'Finished on {shown(row["date_finished"], "date")}.' if row["date_finished"] else f'{escape(row["status"])}.'


def _events(parts, replies=(), pins=None):
    """Contacts, payments, papers and changes in one list, newest first. The words are safe HTML. pins: the client, when this person may pin a contact."""
    lines = []

    def add(part, day, what, about, words, foot="", **more):
        lines.append({"part": part, "day": day, "what": what, "about": about, "words": words, "foot": foot, "number": None} | more)
    for row in parts["contacts"] or []:
        promise = f' Call back promised for {shown(row["call_back_promised_for"], "date")}. ' if row["call_back_promised_for"] else ""
        if promise:
            promise += f'Called back on {shown(row["call_back_made_on"], "date")}.' if row["call_back_made_on"] else "Nobody called back."
        waits = "" if row["how"] else f' <strong>{escape(say("not_confirmed_note"))}</strong>'  # only the own words were kept
        foot = f'<a href="/records/contacts/{row["contact_id"]}">{row["contact_id"]}</a>' + (f', {escape(row["reason"])}' if row["reason"] else "") + (f'. Written by {escape(row["written_by"])}' if row["written_by"] else "")
        add("contacts", row["date"], row["how"] or "Contact", shown(row["direction"]) if row["how"] else "", shown(row["what_was_said"]) + promise + waits, foot, number=row["contact_id"], reply=row["contact_id"] in replies, pins=pins,
            missed=bool(promise) and not row["call_back_made_on"] and row["call_back_promised_for"] < TODAY.isoformat())
    for row in parts["withdrawals"] or []:
        note = f' {escape(row["note"])}.' if row["note"] and row["status"] != "On hold" else ""
        add("withdrawals", row["date_asked"], "Withdrawal", shown(row["product"]), f'{_pounds(row["amount_asked"])} asked for. {_paid(row)}{note}')
    for row in parts["transfers"] or []:
        add("transfers", row["papers_received"], "Transfer", "Pension moved to us" if row["in_or_out"] == "In" else "Pension moved away from us", f'{_pounds(row["amount"])}. {_finished(row)}')
    for row in parts["charges"] or []:
        asked = "The client asked for it." if row["client_asked"] == "Yes" else "The client did not ask for it."
        add("charges", row["date_taken"], "Charge", shown(row["service"]), f'{_pounds(row["amount"])}. {asked}' + (f' {escape(row["note"])}.' if row["note"] else ""))
    for row in parts["address_changes"] or []:
        done = f'Changed on {shown(row["date_changed"], "date")}.' if row["date_changed"] else "Not changed yet."
        add("address_changes", row["date_asked"], "New address", "Asked for by the client", f'{shown(row["new_address"])}. {done}')
    for row in parts["changes"] or []:
        add("changes", row["changed_on"], "Change", shown(row["field"]), f'From {shown(row["old_value"])} to {shown(row["new_value"])}. Changed by {shown(row["changed_by"])}.')
    for row in parts["papers"] or []:
        if row["added_on"]:
            add("papers", row["added_on"], "Paper", shown(row["type"]), f'Added by {shown(row["added_by"])}.')
    for row in parts["updates"] or []:
        add("updates", row["day"], escape(row["words"]), escape(row["about"]), "", f"From {NAMES[row['tool']]}")
    return sorted(lines, key=lambda line: line["day"], reverse=True)


# On the right

def _payments(parts):
    """Withdrawals and transfers, the open ones first."""
    if parts["withdrawals"] is None and parts["transfers"] is None:
        return ""
    lines = [(bool(row["date_paid"]), row["date_asked"], f'Withdrawal, {_pounds(row["amount_asked"])}', _paid(row)) for row in parts["withdrawals"] or []]
    lines += [(bool(row["date_finished"]), row["papers_received"], f'Transfer {"in" if row["in_or_out"] == "In" else "out"}, {_pounds(row["amount"])}', _finished(row)) for row in parts["transfers"] or []]
    lines.sort(key=lambda line: line[1], reverse=True)
    lines.sort(key=lambda line: line[0])
    return card("Payments", len(lines), "".join(f'<li>{what}<span class="note">{state}</span></li>' for _, _, what, state in lines), "None.")


def _people(part, rows):
    keys = [key for key in part.fields if rows and key in rows[0] and key not in ("client_id", "person_id", "role", "full_name")]
    return card("Linked people", len(rows), "".join(f'<li>{shown(row["full_name"])}<span class="note">{shown(row["role"])}</span><details><summary>Details</summary>' + facts([(part.fields[key].name, shown(row[key], part.fields[key].kind)) for key in keys]) + "</details></li>\n" for row in rows), "Nobody.")


def _papers(parts, names, may_correct):
    if parts["papers"] is None:
        return ""
    lines = "".join(f'<li><a href="/papers/{escape(row["paper_id"])}">{escape(row["type"])}</a><span class="note">{escape(names.get(row["person_id"], "The client"))}</span>'
                    f'<details><summary>Details</summary>{facts([("Issue date", shown(row["issue_date"], "date")), ("Expiry date", shown(row["expiry_date"], "date") if row["expiry_date"] else "No expiry date"), ("Original sent by post", _original(row, may_correct))])}</details></li>\n' for row in parts["papers"])
    return card("Papers", len(parts["papers"]), lines, "We hold no papers.", '<p><a href="#add" data-opens="#add">Add a file</a></p>' if may_correct else "")


def _original(row, may_correct):
    """Did the original come by post? A person can correct it."""
    if not may_correct:
        return escape(row["original_by_post"])
    buttons = " ".join(f'<button name="original" value="{one}" class="quiet">{one}</button>' for one in ("Yes", "No") if one != row["original_by_post"])
    return f'{escape(row["original_by_post"])}<details><summary>Correct</summary><form method="post" action="/papers/{escape(row["paper_id"])}/original">{buttons}</form></details>'
