"""The papers that people added: the line of waiting files, and what was read from one of them."""
from html import escape

from app import files, note_page
from app.intake import FAILED
from app.pages import NOT_RECORDED, day, facts, shown, table
from app.papers import FORM_PAGE_1, TYPES
from app.saving import WHY_UNDO
from app.texts import say

HIDDEN = "Hidden. Only New Business can see this."
GROUP_F = {"source_of_wealth"}


def box(client="", new_clients=False):
    """The list under "Add" on every page, for people who may add papers. drop.js lets them drop a file anywhere. client: the client whose page is open. new_clients: this person may type in a new client."""
    kinds, about = ",".join(files.KINDS), f"?client={escape(client)}" if client else ""
    by_hand = '\n<li><a href="/new-clients/new">New client <span>who has no form</span></a></li>' if new_clients else ""
    return f"""<details class="drop" id="add"><summary>Add</summary><div><ul><li><a href="/notes/new{about}" data-opens="#note">Note <span>about a call or a message</span></a></li>
<li><a href="/meetings/new{about}" data-opens="#meeting">Meeting</a></li>
<li><a href="/tasks/new{about}" data-opens="#task">Task</a></li>{by_hand}</ul>
<form method="post" action="/add" enctype="multipart/form-data" class="add"><label>File: drop it on the page, or choose it here. PDF, JPG, PNG or saved email
<input type="file" name="file" accept="{kinds}" required></label>
<fieldset><legend>Did the original come by post?</legend><label class="choice"><input type="radio" name="original" value="Yes" required> Yes</label> <label class="choice"><input type="radio" name="original" value="No"> No</label></fieldset><button class="quiet">Add the file</button></form></div></details>
<script src="/static/drop.js" defer></script>
"""


def listed(items):
    if not items:
        return "<p>No papers yet.</p>\n"
    return table(["Paper", "Added on", "Added by", "State", "Type"], [[f'<a href="/added/{one["id"]}">{escape(one["name"])}</a>', day(one["added_at"][:10]), escape(one["who"]), one["state"],
                 escape(one["reading"]["type"]) if one["reading"] else ""] for one in items], "Added papers")


def undo_form(number):
    """Undo asks why, from a fixed list."""
    choices = "".join(f"<option>{one}</option>" for one in WHY_UNDO)
    return f'<form method="post" action="/added/{number}/undo"><label>Why? <select name="why" required><option value="">Choose one</option>{choices}</select></label> <button class="quiet">Undo</button></form>'


def undo_button(item, reason):
    """Undo is one click, for the person who added the paper and for the team leader. reason: why it is not possible."""
    if reason:
        return f'<p class="note">{escape(reason)}</p>\n'
    return undo_form(item["id"]) + "\n"


def only_the_state(item, undo=""):
    """For the person who added a paper that they may not open: that it arrived, and where it went."""
    client = f'<a href="/clients/{item["client_id"]}">{item["client_id"]}</a>' if item["client_id"] else "None"
    return facts([("Added by", f'{escape(item["who"])}, on {day(item["added_at"][:10])}'), ("State", item["state"]), ("Type of paper", escape(item["reading"]["type"])), ("Client", client)]) + undo + "<p>New Business can open this paper.</p>\n"


def body(item, sees_wealth, undo="", fields=None):
    client = [("Client", f'<a href="/clients/{item["client_id"]}">{item["client_id"]}</a>')] if item["client_id"] else []
    text = facts([("Added by", f'{escape(item["who"])}, on {day(item["added_at"][:10])}'), ("State", item["state"]), *client]) + (f'<p><a href="/added/{item["id"]}/file">Open the file</a></p>\n' if item["file"] else "") + undo
    if item["state"] == FAILED:
        return text + f'<p>{escape(item["problem"])}</p>\n'
    if not item["reading"]:
        return text + "<p>The AI has not read this file yet. Open this page again in a minute.</p>\n"
    note = item["reading"].get("note")
    if typed := item["reading"].get("typed"):
        return text + f"<h2>What was typed</h2>\n<blockquote>{escape(typed)}</blockquote>\n" + facts([(one["name"], _value(one["value"])) for one in item["reading"]["values"] if one["value"]])
    return text + (note_page.entry(note, fields) if note else "") + (_reading(item["reading"], sees_wealth) if item["file"] else "")


def _reading(found, sees_wealth):
    same_type = found["type"] == found["type_by_rule"]
    text = "<h2>What it is</h2>\n" + facts([("Type of paper", escape(found["type"])), ("Words on the paper", "The AI found no type. Only the words on the paper name this one, so a person confirms it." if found.get("only_the_rule") else "They show the same type." if same_type else
                                            f"They show another type: {escape(found['type_by_rule'])}." if found["type_by_rule"] else "They do not show a type that the CRM knows.")])
    if found["order"]:
        text += f'<p class="message">This paper tells the AI to do something. The CRM does not follow it. The line is: "{escape(found["order"])}"</p>\n'
    if found["bank_details"]:
        text += '<p class="message">This paper shows bank details. The CRM does not store them.</p>\n'
    text += _client(found) + _values(found, sees_wealth)
    return text + (f'<p class="note">Read in {found["seconds"]} seconds.</p>\n' if found["seconds"] is not None else "")


def _client(found):
    if found["type"] == "Application form":
        return "<h2>Which client</h2>\n<p>A new client.</p>\n"
    client = found["client"]
    if not client or not client["client"]:
        return "<h2>Which client</h2>\n<p>No client has the name on this paper.</p>\n" if TYPES[found["type"]][1] else ""
    text = f'<h2>Which client</h2>\n<p><a href="/clients/{client["client"]}">{client["client"]}</a>. ' + (
        f"The name agrees, and also: {escape(', '.join(client['agreed']))}." if client["agreed"] else "Only the name agrees. One more detail is needed to be sure.") + "</p>\n"
    if client["differences"]:
        text += "<p>This differs from our record. Nothing was changed.</p>\n" + table(["Detail", "In our record", "On the paper"], [
            [escape(name), _value(ours), _value(theirs)] for name, ours, theirs in client["differences"]], "Differences")
    return text


def _value(value):
    text = str(value)
    is_date = len(text) == 10 and text[4] == text[7] == "-" and text.replace("-", "").isdigit()
    return shown(text, "date" if is_date else "text")


def _values(found, sees_wealth):
    if not found["values"]:
        return ""
    rows = []
    for one in found["values"]:
        hidden = one["key"] in GROUP_F and not sees_wealth
        second = "The same" if one["second"] is None else f'<strong>The second reading is different:</strong> {_value(one["second"]) if one["second"] else "nothing found"}'
        rows.append([escape(one["person"] or ""), escape(one["name"]), HIDDEN if hidden else _value(one["value"]), "" if hidden else second, "" if hidden else escape(one["place"])])
    text = "<h2>What was read</h2>\n" + table(["Person", "Detail", "Read by the AI", "Second reading" if found["is_picture"] else "In the text of the file", "Line on the paper"], rows, "Details")
    if found["type"] == "Application form":
        without = [(key, detail.name) for key, detail in FORM_PAGE_1.items() if key in ("client_type", "product", "amount", "phone", "email", "prefers", "how_met", "source_of_wealth") and key not in {one["key"] for one in found["values"]}]
        missing = [name for key, name in without if [None, key] in (found.get("empty") or [])]
        text += f"<p>{NOT_RECORDED} on the form: {escape(', '.join(missing))}.</p>\n" if missing else ""
        not_read = [name for _, name in without if name not in missing]
        text += f"<p>{escape(say('could_not_read', detail=', '.join(not_read)))}</p>\n" if not_read else ""
    return text
