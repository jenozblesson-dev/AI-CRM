"""The call to the AML team that the Head of New Business records before closing a question that a worry can stand behind.

A call that the AML team asks for is recorded in its own section and not here. This one is asked for every such question, whatever anybody clicked before. All of it is chosen, and nobody can type words of their own. It is saved only in the reserved part of the record.
"""
from datetime import date, time
from html import escape

from app import access, checking, reserve, rules, texts

FIELDS = "phoned_by", "spoke_to", "phoned_day", "phoned_time"
MISSING = "Please choose who phoned, whom they spoke to, and the day and the time of the call."
WRONG_DAY = "The call cannot be from before the day this came up, and not from the future."


def _people(parts, fits):
    return [person for _, person, job, _, status in parts.staff.rows() if status == "Active" and fits(access.of({"job": job}))]


def callers(parts):
    return _people(parts, lambda may: may.checks)


def called(parts):
    return _people(parts, lambda may: may.reads_the_reserved_part)


def read(parts, finding, given):
    """The call before a question is closed. given: what was chosen, by the names in FIELDS."""
    try:
        when = date.fromisoformat(given["phoned_day"]).isoformat(), f'{time.fromisoformat(given["phoned_time"]):%H:%M}'
    except ValueError:
        raise checking.NotPossible(MISSING) from None
    if given["phoned_by"] not in callers(parts) or given["spoke_to"] not in called(parts):
        raise checking.NotPossible(MISSING)
    if when[0] < _first_day(parts, finding) or " ".join(when) > parts.moment():
        raise checking.NotPossible(WRONG_DAY)
    return checking.Call(given["phoned_by"], given["spoke_to"], *when)


def _first_day(parts, finding):
    with parts.database.change() as db:
        return reserve.came_up_on(db, finding["finding_id"])


def fields(parts, finding, given):
    """The part of the form for the call. given: what was chosen before, when something was missing."""
    words = texts.write("call_before_closing", parts.today(), rules.Case(today=parts.today()))
    days = f'min="{_first_day(parts, finding)}" max="{parts.today().isoformat()}"'
    return f"""<fieldset><legend>Your call to the AML team</legend>
<p>{escape(words)}</p>
<div class="row">{_choice("phoned_by", "Who phoned", callers(parts), given)}
{_choice("spoke_to", "Whom they spoke to", called(parts), given)}
<label>Day<input class="below" type="date" name="phoned_day" value="{escape(given.get("phoned_day", ""))}" {days}></label>
<label>Time<input class="below" type="time" name="phoned_time" value="{escape(given.get("phoned_time", ""))}"></label></div></fieldset>
"""


def _choice(name, words, people, given):
    options = "".join(f'<option{" selected" if one == given.get(name) else ""}>{escape(one)}</option>' for one in people)
    return f'<label>{words}<select class="below" name="{name}"><option value="">Please choose</option>{options}</select></label>'
