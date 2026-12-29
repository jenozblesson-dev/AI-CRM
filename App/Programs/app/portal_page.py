"""What the CRM shows about the client portal: the changes that clients asked for there, and the box on the page of a client."""
from html import escape

from app.changes import KINDS, WAYS
from app.check_page import how_you_know
from app.pages import card, day, message, shown
from app.portal import ADDRESS, PHOTO
from app.texts import say


def changes(rows, names):
    """In "Please check" for Customer Services and Client Care. Nobody can change the new value here, because the client typed it."""
    text = ""
    for one in rows:
        other = message(say("portal_other_value", old=one["old"] or "nothing")) if one["differs"] else ""
        paper = f'<p><a href="/added/{one["added_id"]}">The paper that the client sent with it</a></p>' if one["added_id"] else ""
        end = ' <button name="do" value="end" class="quiet" formnovalidate>End it, nobody could be reached</button>' if one["late"] else ""
        text += f"""<section class="box"><h3><a href="/clients/{one["client_id"]}">{escape(names.get(one["client_id"], one["client_id"]))}</a>: {escape(KINDS[one["field"]])}</h3>
{other}<p>We hold now: {shown(one["held"])}<br>New: <strong>{escape(one["new"])}</strong><br><span class="note">Asked on {day(one["asked_on"])}</span></p>{paper}
<form method="post" action="/portal-changes/{one["id"]}" class="boxes">{how_you_know(WAYS)}<p class="buttons"><button name="do" value="confirm" class="confirm">Confirm</button> <button name="do" value="no" class="quiet" formnovalidate>Not used</button>{end}</p></form></section>
"""
    return f"<h2>Changes that clients asked for on the portal</h2>\n{text}" if text else ""


def box(client_id, wishes, needed, may_ask):
    """wishes: the forms that this person may open. needed: the papers that the portal asks the client for. may_ask: this person may ask for one."""
    lines = "".join(f'<li>{escape(one["kind"])}<span class="note">Asked on the portal since {day(one["since"])}</span></li>\n' for one in needed)
    lines += "".join(f'<li><a href="/wishes/{one["id"]}">Wishes form</a><span class="note">Came on {day(one["day"])}. {escape(say("portal_wishes_check"))}</span></li>\n' for one in wishes)
    kinds = "".join(f"<option>{escape(kind)}</option>" for kind in (PHOTO, ADDRESS))
    form = f'<form method="post" action="/clients/{client_id}/portal-paper"><p><label>Ask for a paper on the portal <select name="kind">{kinds}</select></label></p><p><button class="quiet">Ask for it</button></p></form>' if may_ask else ""
    return card("Client portal", len(needed) + len(wishes), lines, "Nothing is asked for.", form) if lines or form else ""


def own_tasks(tasks, names):
    """For somebody without the page "Tasks", such as the Data Protection Officer."""
    lines = "".join(f'<li><strong>{escape(one["what"])}</strong><br><a href="/clients/{one["client_id"]}">{escape(names.get(one["client_id"], one["client_id"]))}</a><br><span class="note">Due: {day(one["due"])}</span>'
                    f'<form method="post" action="/own-tasks/{one["task_id"]}"><button class="quiet">Done</button></form></li>\n' for one in tasks)
    return f'<section class="box"><h2>My tasks</h2><ul class="items">{lines}</ul></section>\n' if lines else ""
