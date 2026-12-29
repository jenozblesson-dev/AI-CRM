"""The page "Added by the AI": what the tool did alone, what it suggested, second checks and the two switches."""
from html import escape
from statistics import median

from app import ai_record, gate, rules, second_checks, texts, undo
from app.pages import choices, day, facts, table

ADDRESS, HIDDEN = "/done-by-the-ai", "Hidden"


def body(parts, may):
    """may.leads: the Head of New Business, who does the checks and uses the switches. Compliance only looks."""
    return _waiting(parts, may) + _switches(parts, may.leads) + _alone(parts) + _suggested(parts, may.groups)


def _line(number):
    return f'<a href="{ADDRESS}/{number}">{number}</a>'


def when(moment):
    date, _, time = moment.partition(" ")
    return f"{day(date)}, {time.rpartition(':')[0]}"


def _waiting(parts, may):
    rows = [[_line(line["line_number"]), escape(line["what_was_done"]), line["client_id"], when(line["saved_on"]), _due(parts, line, may)] for line in second_checks.waiting(parts)]
    return "<h2>Second checks</h2>\n" + (table(["Line", "What", "Client ID", "Done on", "Look at it by"], rows, "Second checks") if rows else "<p>No second check waits.</p>\n")


def _due(parts, line, may):
    try:
        late = second_checks.due(line) < parts.today()
    except rules.NoRule:
        late = False
    return escape(texts.day_or_gap(parts.today(), lambda: second_checks.due(line), may.checks)) + (" (late)" if late else "")


def _switches(parts, may_use):
    text = "<h2>Switches</h2>\n"
    for job, name in gate.SWITCH.items():
        on = gate.is_on(parts, job)
        uses = gate.uses_of(parts, job)
        last = f" Last used on {when(uses[-1]['used_at'])} by {escape(uses[-1]['used_by'])}{': ' + escape(uses[-1]['reason']) if uses[-1]['reason'] else ''}." if uses else ""
        text += f'<h3>{name}</h3>\n<p>This is <strong>{"on" if on else "off"}</strong>.{last}</p>\n'
        if may_use:
            text += f'<form method="post" action="{ADDRESS}/switch"><input type="hidden" name="job" value="{job}">' + (
                '<button name="put" value="Off" class="quiet">Switch it off</button></form>\n' if on else
                "<fieldset><legend>Why is it switched on again?</legend>\n" + choices("reason", gate.reasons(parts)) + '</fieldset>\n<button name="put" value="On">Switch it on</button></form>\n')
    return text


def _alone(parts):
    checked = {row["line_number"]: row["check_result"] for row in parts.database.rows("second_checks")}
    undone = {row["line_number"]: undo.in_words(row) for row in parts.database.rows("undos")}
    rows = [[_line(row["line_number"]), when(row["saved_on"]), escape(row["what_was_done"]), row["client_id"], checked.get(row["line_number"], row["second_check"]), f"Yes. {undone[row['line_number']]}" if row["line_number"] in undone else row["undone"]] for row in reversed(parts.database.rows("ai_saves"))]
    return "<h2>Done alone</h2>\n" + (table(["Line", "When", "What", "Client ID", "Second check", "Undone"], rows, "Done alone") if rows else "<p>Nothing yet.</p>\n")


def _suggested(parts, groups):
    lines = parts.database.rows("suggestions")
    if not lines:
        return "<h2>Suggested, and a person decided</h2>\n<p>Nothing yet.</p>\n"
    rows = [[_line(row["line_number"]), when(row["suggested_on"]), row["application_id"], escape(row["about"]), escape(row["detail"]), _value(row, "suggested", groups), row["decided"], _value(row, "changed_to", groups)] for row in reversed(lines)]
    return ("<h2>Suggested, and a person decided</h2>\n" + f"<p>Middle time for a decision, for all {len(lines)} together: {round(median(row['seconds'] for row in lines))} seconds</p>\n"
            + table(["Line", "When", "Application", "About", "Detail", "Suggested", "Decided", "Changed to"], rows, "Suggested"))


def _value(row, key, groups):
    """A person who may not see a group of data sees that something was changed, but not what."""
    return "" if row[key] is None else escape(row[key]) if row["value_group"] in groups else HIDDEN


def one_line(parts, number, may, message=""):
    """All facts of one line. Only here it is seen who decided."""
    line = next((row for part in ("ai_saves", "suggestions") for row in parts.database.rows(part) if row["line_number"] == number), None)
    if not line:
        return None
    part = "suggestions" if "suggestion_id" in line else "ai_saves"
    values = {key: _value(line, key, may.groups) if key in ("suggested", "changed_to") else "" if line[key] is None else when(line[key]) if key in ("saved_on", "suggested_on") else escape(str(line[key])) for key in parts.database.fields.parts[part].fields}
    text = message + facts([(field.name, values[field.key] or "Nothing") for field in parts.database.fields.parts[part].fields.values()])
    taken_back = undo.of_line(parts, number)
    if taken_back:
        text += f"<h2>Undone</h2>\n<p>{undo.in_words(taken_back)}. {escape(taken_back['undone_by'])}, {when(taken_back['undone_at'])}</p>\n"
    if part == "suggestions" or line["second_check"] != ai_record.NEEDED:
        return text
    checked = second_checks.of_line(parts, number)
    if checked:
        kind = f" ({escape(checked['mistake'])})" if checked["mistake"] else ""
        return text + f"<h2>Second check</h2>\n<p>{checked['check_result']}{kind}. {escape(checked['checked_by'])}, {when(checked['checked_on'])}</p>\n"
    if not may.leads:
        return text
    return text + f"""<h2>Second check</h2>
<form method="post" action="{ADDRESS}/{number}"><fieldset><legend>Was this right?</legend>
{choices("result", (second_checks.RIGHT, second_checks.WRONG))}</fieldset>
<fieldset><legend>If it was wrong: what kind of mistake?</legend>
{choices("mistake", second_checks.kinds(parts))}</fieldset>
<button>Save the check</button></form>
"""
