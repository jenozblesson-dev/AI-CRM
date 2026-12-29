"""The page "Added by the AI": what the AI did alone, with the second checks and the switch, and what it suggested."""
from html import escape

from app.added_page import undo_form
from app.gate import REASONS
from app.pages import day, message, shown, table
from app.saving import CHECK_NEEDED, WRONG
from app.texts import say

HIDDEN, NOT_SHOWN, NEWEST = "Hidden", "A paper that this page may not show", 200


def for_the_team_leader(on, uses, saves, suggestions, groups, group_of, missing=()):
    """missing: the numbers of lines that were deleted outside the app. groups: what this person may see. group_of: gives the group of a suggestion."""
    warning = message(say("lines_missing", numbers=", ".join(map(str, missing[:20])))) if missing else ""
    return warning + _switch(on, uses) + _saves(saves) + _suggestions(suggestions, groups, group_of)


def for_a_checker(saves):
    """The Head of New Business, New Business and Client Care see only the items that wait for their own second check."""
    return "<p>These items wait for your second check.</p>\n" + _saves(saves) if saves else "<p>No item waits for your second check.</p>\n"


def _switch(on, uses):
    text = f"<h2>Automatic saving is {'on' if on else 'off'}</h2>\n"
    if on:
        text += """<p>""" + say("saving_is_on") + """</p>
<form method="post" action="/by-ai/switch"><button name="turn" value="off" class="quiet">Switch off</button></form>
"""
    else:
        choices = "".join(f'<label class="choice"><input type="radio" name="reason" value="{reason}" required> {reason}</label>\n' for reason in REASONS)
        text += f"""<p>{say('everything_waits')}</p>
<form method="post" action="/by-ai/switch" class="small"><fieldset><legend>Why do you switch it on again?</legend>
{choices}</fieldset><button name="turn" value="on">Switch on</button></form>
"""
    if uses:
        text += table(["When", "Who", "Switched", "Reason"], [[day(one["used_on"]), escape(one["used_by"]), one["turned"], escape(one["reason"] or "Not needed")] for one in uses], "Uses of the switch")
    return text


def _saves(rows):
    """rows: the lines with three more facts for this person: opens (may see it), checks (does the second check) and address (of the paper or client)."""
    text = "<h2>Done by the AI alone</h2>\n"
    if not rows:
        return text + "<p>Nothing yet.</p>\n"
    lines = []
    for row in rows[:NEWEST]:
        client = f'<a href="/clients/{row["client_id"]}">{row["client_id"]}</a>'
        if not row["opens"]:
            lines.append([str(row["line_number"]), row["tool"], f'<span class="nowrap">{day(row["saved_on"])}</span>', NOT_SHOWN, client, "", "", "New Business does the second check.", _undone(row), *[""] * len(FACTS)])
            continue
        lines.append([str(row["line_number"]), row["tool"], f'<span class="nowrap">{day(row["saved_on"])}</span>', f'<a href="{row["address"]}">{escape(row["what_was_done"])}</a>', client,
                      escape(row["from_what"]), escape(row["checks_true"]), _second_check(row), _undone(row), *_facts(row)])
    return text + table(["No.", "Tool", "When", "What the AI did", "Client", "From what", "Fixed checks that were true", "Second check", "Undone", *FACTS], lines, "Done by the AI alone")


def _undone(row):
    if row["undone"] != "No" or not row["may_undo"]:
        return escape(row["undone"])
    return f'No{undo_form(row["item"])}'


FACTS = ("Job", "Made by", "Model", "Version of the rules")


def _facts(row):
    return [escape(str(row[key])) for key in ("job", "made_by", "model", "rules_version")]


def _second_check(row):
    text = f'<strong>{escape(row["second_check"])}</strong>' if row["second_check"].startswith(CHECK_NEEDED) else escape(row["second_check"])
    if not row["second_check"].startswith(CHECK_NEEDED):
        return text
    if not row["checks"]:
        return text + "<br>By Client Care, because you added this file."
    kinds = "".join(f"<option>{kind}</option>" for kind in WRONG)
    address = f'/by-ai/{row["save_id"]}/checked'
    return text + f"""<form method="post" action="{address}"><button name="result" value="Right">Right</button></form>
<form method="post" action="{address}"><label>What is wrong? <select name="kind" required><option value="">Choose one</option>{kinds}</select></label> <button name="result" value="Wrong" class="quiet">Wrong</button></form>"""


def _suggestions(rows, groups, group_of):
    text = "<h2>Suggested by the AI, decided by a person</h2>\n"
    if not rows:
        return text + "<p>Nothing yet.</p>\n"
    lines = []
    for row in rows[:NEWEST]:
        sees = group_of("suggestions", row) in groups
        decided = row["decided"] + (f": {escape(row['changed_to']) if sees else HIDDEN}" if row["changed_to"] else "")
        seconds = f"{row['decided_by']}, " + (f"after {row['seconds']} seconds" if row["seconds"] is not None else "time not recorded")
        lines.append([str(row["line_number"]), escape(row["tool"]), f'<span class="nowrap">{day(row["suggested_on"])}</span>', escape(row["about"]) + (f", {row['client_id']}" if row["client_id"] else ""),
                      f'{escape(row["detail"])}: {_value(row["suggested"]) if sees else HIDDEN}', (shown(row["from_words"]) if sees else HIDDEN), decided, escape(seconds), *_facts(row)])
    return text + table(["No.", "Tool and model", "When", "About which item", "What it suggested", "From which words", "What the person decided", "Who, and after how long", *FACTS], lines, "Suggested by the AI")


def _value(text):
    is_date = len(text) == 10 and text[4] == text[7] == "-" and text.replace("-", "").isdigit()
    return shown(text, "date" if is_date else "text")
