"""The box for a rough note, what became of it, contacts and tasks by hand, and the alert for the team leader."""
from html import escape

from app import days
from app.pages import day, facts, message, shown, table
from app.rules import TODAY
from app.second import as_date
from app.texts import say

CHOICES = ("how", "direction", "reason")
CALLED_BACK = "This was the call back that we had promised"
MORE_TASKS = 1  # empty boxes for a task that the AI did not see


def box(client=""):
    hint = "" if client else " Name the client in the note."
    return f"""<form method="post" action="/notes"><label>Write a note about a call or a message
<textarea name="text" rows="3" maxlength="2000" required></textarea></label><input type="hidden" name="client" value="{escape(client)}">
<p><button>Save the note</button> <a href="/contacts/new?client={escape(client)}">Fill in the entry by hand</a></p>
<p class="note">Type it as you like. The AI writes the entry and the tasks.{hint}</p></form>
"""


def meeting_box(client="", sent=None, problem=""):
    """The same way as a note, with the day of the meeting."""
    sent = sent or {}
    hint = "" if client else " Name the client in the text."
    return message(problem) + f"""<form method="post" action="/meetings"><p><label>Day of the meeting <input type="date" name="day" value="{escape(sent.get("day") or TODAY.isoformat())}" max="{TODAY.isoformat()}" required></label></p>
<label>What was discussed <textarea name="text" rows="4" maxlength="2000" required>{escape(sent.get("text", ""))}</textarea></label><input type="hidden" name="client" value="{escape(client)}">
<p><button>Save the meeting</button></p>
<p class="note">Type it as you like. The AI writes the entry and the tasks, and you confirm them.{hint}</p></form>
"""


def task_form(client=""):
    number = f'<input type="hidden" name="client" value="{escape(client)}"><input type="hidden" name="back" value="{escape(client)}">' if client else '<p><label>Client number <input name="client" size="10" required></label></p>'
    return f"""<form method="post" action="/tasks" class="boxes">{number}
<p><label>What <input name="what" size="40" required></label></p><p><label>Due <input name="due" size="16" placeholder="5 January 2027" required></label></p><p><button>Add the task</button></p></form>
"""


def due_day(row):
    return shown(row["due"], "date") if row["due"] else escape(days.not_known())


def short_alert(items):
    """On every page of the team leader but Home, until each alert is read."""
    return f'<div class="message danger short" role="alert"><p>{escape(say("danger_for_leader"))} <a href="/#alert">Read the alert</a></p></div>\n' if items else ""


def alert(items, may_close=True):
    """Danger, at the top of the team leader's Home."""
    lines = "".join(f'<li><a href="/added/{one["id"]}">{escape(one["name"])}, {day(one["added_at"])}</a>' + (f' about <a href="/clients/{one["client_id"]}">{one["client_id"]}</a>' if one["client_id"] else "")
                    + (f'<blockquote>{escape(own)}</blockquote>' if (own := one["reading"]["note"].get("danger_words")) else "")
                    + (f'<form method="post" action="/alerts/{one["id"]}"><button class="quiet">I have read this</button></form>' if may_close else "") + "</li>\n" for one in items)
    return f'<section class="message danger" id="alert" role="alert"><p><strong>{escape(say("danger_for_leader"))}</strong></p><ul>{lines}</ul></section>\n' if items else ""


def suspicion():
    """The words are not shown again, and they were not kept."""
    return message(say("suspicion"))


def pass_on(number, day):
    """One click passes on what was heard in a call or read in a note."""
    when = f'<label>Day on which the client complained <input type="date" name="day" value="{day}" max="{day}"></label> ' if day else ""  # an email brings its own date
    return f'<form method="post" action="/added/{number}/pass-on" class="message"><p>{escape(say("may_be_a_complaint"))}</p>{when}<button>Pass it on to the complaints agent</button></form>\n'


def hints(note, client, count, first, new_detail, number=None, complained=None):
    """What the person should see at once. count and first: the contacts with the same reason, and the day of the first one. number: of the item, when this person may pass it on. complained: the day of a call, a note or a letter."""
    lines = [say("danger")] if note["danger"] else []
    passed = note.get("passed")
    lines += [f"{say('passed_on', date=day(passed[:10]))} {say('passed_on_undo')}"] if passed else [say("complaint_waits")] if note.get("try_again") else [say("may_be_a_complaint")] if note["complaint"] and not number and not _asks(note) else []
    lines += [say("portal_sorted_as", about=note["portal"])] if note.get("portal") else []
    lines += [say("same_reason", count=count, reason=note["reason"], date=day(first))] if client and count > 1 else []
    lines += [say("support_prepared", support=note["support"])] if note["support"] else []
    lines += [say("new_detail_in_note")] if new_detail else []
    return (pass_on(number, complained) if number and note["complaint"] and not passed else "") + "".join(message(one) for one in lines)


def _asks(note):
    return bool(note.get("complaint_doubt")) and not note.get("complaint_answer")


def _is_it_a_complaint(note):
    """The question for a person, when the AI is not sure. Nothing is chosen before."""
    if not note.get("complaint_doubt"):
        return ""
    choices = "".join(f'<label class="choice"><input type="radio" name="note|complaint" value="{one}"{" checked" if note.get("complaint_answer") == one else ""} required> {one}</label>\n' for one in ("Yes", "No"))
    return f'<fieldset><legend>Is this a complaint?</legend>\n<blockquote>{escape(note["complaint_doubt"])}</blockquote>\n{choices}</fieldset>\n'


def entry(note, fields):
    """The clean entry, its tasks, and the person's own words under it."""
    names = fields.parts["contacts"].fields
    text = "" if note.get("only_tasks") else "<h2>The entry</h2>\n" + facts([(names[key].name, shown(note[key])) for key in ("how", "direction", "reason", "what_was_said")])
    if note["tasks"]:
        text += table(["Task", "Due"], [[escape(one["what"]), _due(one["due"])] for one in note["tasks"]], "Tasks")
    if (note.get("closed") or {}).get("contacts"):
        text += f"<p>Closed the promised call back of {escape(', '.join(note['closed']['contacts']))}.</p>\n"
    return text + (f'<h2>What was typed</h2>\n<blockquote>{escape(note["text"])}</blockquote>\n' if note.get("text") else "")


def _due(value):
    return shown(value, "date") if value and as_date(value) == value else escape(value or "No date")


def boxes(note, fields):
    """The entry as boxes, for a person who decides."""
    names = fields.parts["contacts"].fields
    text = '<input type="hidden" name="note|what_was_said" value="">' if note.get("only_tasks") else "".join(f"<p><label>{escape(names[key].name)} {select(f'note|{key}', names[key].choices, note[key])}</label></p>\n" for key in CHOICES)
    text = _is_it_a_complaint(note) + text
    text += "" if note.get("only_tasks") else f'<p><label>{escape(names["what_was_said"].name)}<br><textarea name="note|what_was_said" rows="4">{escape(note["what_was_said"])}</textarea></label></p>\n'
    for n, one in enumerate([*note["tasks"], *[{"what": "", "due": ""}] * MORE_TASKS]):
        due = day(one["due"]) if as_date(one["due"] or "") == one["due"] and one["due"] else one["due"] or ""
        text += f'<p><label>Task <input name="note|task|{n}|what" value="{escape(one["what"])}" size="40"></label> <label>Due <input name="note|task|{n}|due" value="{escape(due)}" size="16"></label></p>\n'
    text += f'<p><label>Support that the client asked for <input name="note|support" value="{escape(note["support"])}" size="40"></label></p>\n' if note["support"] else ""
    text += f'<p><label class="choice"><input type="checkbox" name="note|called_back" value="yes"{" checked" if note["called_back"] else ""}> {CALLED_BACK}</label></p>\n' if note["called_back"] else ""
    return text


def typed(sent):
    """The boxes of the entry, or nothing when the form had none."""
    if "note|what_was_said" not in sent:
        return None
    numbers = sorted({int(name.split("|")[2]) for name in sent if name.startswith("note|task|") and name.split("|")[2].isdigit()})
    return {key: str(sent.get(f"note|{key}", "")) for key in (*CHOICES, "what_was_said", "complaint", "called_back")} | ({"support": str(sent["note|support"])} if "note|support" in sent else {}) | {
        "tasks": [{key: str(sent.get(f"note|task|{n}|{key}", "")) for key in ("what", "due")} for n in numbers]}


def select(name, choices, value):
    options = "".join(f'<option{" selected" if one == value else ""}>{escape(one)}</option>' for one in ("", *choices))
    return f'<select name="{escape(name)}">{options}</select>'


def by_hand(sent, fields, problem="", note=""):
    """The form for a contact without the AI. note: what the person had typed before."""
    names = fields.parts["contacts"].fields
    value = lambda key, other="": escape(sent.get(key, other))  # noqa: E731
    choices = "".join(f"<p><label>{escape(names[key].name)} {select(key, names[key].choices, sent.get(key))}</label></p>\n" for key in CHOICES)
    return message(problem) + (f"<h2>Your note</h2>\n<blockquote>{escape(note)}</blockquote>\n" if note else "") + f"""<form method="post" action="/contacts" class="boxes">
<p><label>Client number <input name="client" value="{value('client')}" size="10" required></label></p>
<p><label>Date <input name="date" value="{value('date', day(TODAY.isoformat()))}" size="16" required></label></p>
{choices}<p><label>{escape(names["what_was_said"].name)}<br><textarea name="what_was_said" rows="4" required>{value('what_was_said')}</textarea></label></p>
<p><label>{escape(names["for_client"].name)}<br><textarea name="for_client" rows="2">{value('for_client')}</textarea></label> <span class="note">Only a message that the client may read. Leave it empty for a note of our own.</span></p>
<p><label>Task <input name="task" value="{value('task')}" size="40"></label> <label>Due <input name="due" value="{value('due')}" size="16"></label></p>
<p><label class="choice"><input type="checkbox" name="called_back" value="yes"> {CALLED_BACK}</label></p>
<p><button>Save the entry</button></p></form>
"""


VIEWS = {"mine": "My tasks", "all": "Everyone's tasks", "late": "Late"}


def tasks(rows, may, names, people, view, counts, problem=""):
    """may: the numbers of the tasks that this person can change. names: {client ID: name}. people: who can get a task. counts: how many each view has."""
    tabs = "".join(f'<a href="/tasks?view={key}"{" aria-current=true" if key == view else ""}>{name} <span>{counts[key]}</span></a>' for key, name in VIEWS.items())
    text = message(problem) + f'<nav class="views" aria-label="Whose tasks">{tabs}</nav>\n' + (f"<p>{len(rows)} open task{'' if len(rows) == 1 else 's'}.</p>\n" if rows else "<p>No open tasks.</p>\n")
    lines = []
    for row in rows:
        address, late = f'/tasks/{row["task_id"]}', bool(row["due"]) and row["due"] < TODAY.isoformat()
        options = "".join(f'<option{" selected" if one == row["owner"] else ""}>{escape(one)}</option>' for one in dict.fromkeys([row["owner"], *people]))
        change = f"""<form method="post" action="{address}"><button name="do" value="done" aria-label="Done: {escape(row["what"])}">Done</button></form>
<details><summary>Move or give</summary><form method="post" action="{address}"><label>New date <input name="due" size="16"></label> <button name="do" value="move" class="quiet">Move</button></form>
<form method="post" action="{address}"><label>Give to <select name="owner">{options}</select></label> <button name="do" value="give" class="quiet">Give</button></form></details>""" if row["task_id"] in may else '<span class="note">Only the owner or the team leader</span>'
        lines.append([escape(row["what"]), f'<a href="/clients/{row["client_id"]}">{escape(names.get(row["client_id"], row["client_id"]))}</a>' if row["client_id"] else "Not a client yet",
                      f"<strong>Late: {due_day(row)}</strong>" if late else due_day(row), escape(row["owner"]), change])
    text += table(["What", "Client", "Due", "Owner", "Change"], lines, "Tasks") if lines else ""
    return text + '<section class="box"><h2>New task</h2>' + task_form() + "</section>\n"
