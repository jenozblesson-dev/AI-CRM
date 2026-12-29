"""Home: the most urgent client in the green panel, beside it what waits for a check and the person's own tasks, and below it the other clients of today and the way to add a file."""
from html import escape

from app.note_page import due_day
from app.pages import day
from app.rules import TODAY

SHOWN = 4  # lines in each part at the side


def body(person, listed, side):
    return f'<h1>Good day, {escape(person.split()[0])}</h1>\n<p class="note">{TODAY:%A} {day(TODAY.isoformat())}</p>\n' + f'<div class="home">{listed}{side}</div>\n'


def side(waiting, tasks, names, prepared=()):
    """waiting: the items on "Please check" that this person sees. tasks: the person's own. prepared: new details of possible clients that wait too."""
    checks = "".join(f'<li><a href="/check">{escape(names.get(one["client_id"], one["client_id"]))}</a><br><span class="note">New detail of a possible client</span></li>\n' for one in prepared[:SHOWN])
    checks += "".join(f'<li><a href="/added/{one["id"]}">{escape(one["name"])}</a><br><span class="note">{day(one["added_at"])}</span></li>\n' for one in waiting[:SHOWN])
    mine = "".join(f'<li><strong>{escape(one["what"])}</strong><br>' + (f'<a href="/clients/{one["client_id"]}">{escape(names.get(one["client_id"], one["client_id"]))}</a><br>' if one["client_id"] else "") + f'<span class="note">Due: {due_day(one)}</span></li>\n' for one in tasks[:SHOWN])
    return f"""<aside><section class="box"><h2>Please check</h2>{_list(checks, "Nothing is waiting.")}<p><a href="/check">Open the whole list</a></p></section>
<section class="box"><h2>My tasks</h2>{_list(mine, "No open task.")}<p><a href="/tasks">Open all tasks</a></p></section>
</aside>
<section class="box mist add"><h2>Add a file</h2><p>A PDF, photo or saved email. The AI reads it.</p><p><a href="#add" data-opens="#add" class="button quiet">Choose a file</a></p></section>"""


def _list(lines, nothing):
    return f'<ul class="items">{lines}</ul>' if lines else f"<p>{nothing}</p>"
