"""Support notes and permissions on the page of a client, and the list for Client Care on "Please check"."""
from html import escape

from app.pages import message, shown, table
from app.texts import say


def warnings(items):
    """items: [(name of the person on the paper, address of the paper or nothing)]. Until Client Care confirms, nobody shares information."""
    return "".join(f'<p class="message danger">{escape(name) + ": " if name else ""}{escape(say("do_not_share"))}{f" <a href={chr(34)}{address}{chr(34)}>Open the paper</a>" if address else ""}</p>\n' for name, address in items)


def permissions(rows, may):
    if not rows:
        return "<p>Nobody else.</p>\n"
    return table(["Person", "Kind", "Date checked", "Checked by"] + (["Change"] if may else []), [
        [shown(row["person"]), shown(row["kind"]), shown(row["checked_on"], "date"), shown(row["checked_by"])]
        + ([f'<form method="post" action="/permissions/{escape(row["permission_id"])}/end"><button class="quiet">End this permission</button></form>'] if may else []) for row in rows], "Who may speak for this client")


def notes(client, rows, waiting, may, sent):
    """sent: what the person typed and why it was refused, or an empty dict."""
    text = table(["Support needed", "Date the client agreed", "Date of the next check"] + (["Change"] if may else []), [
        [shown(row["support"]), shown(row["agreed_on"], "date"), shown(row["next_check"], "date")]
        + ([f'<form method="post" action="/support-notes/{escape(row["note_id"])}"><button name="do" value="checked" class="quiet">Checked today</button> <button name="do" value="remove" class="quiet">Remove</button></form>'] if may else [])
        for row in rows], "Support needed") if rows else "<p>No support note.</p>\n"
    for one in waiting:
        text += f'<div class="prepared"><p><strong>Prepared: {escape(one["support"])}</strong><br>From the contact of {shown(one["date"], "date")}: {escape(one["words"])}</p>\n'
        if may:
            mine = sent if sent.get("contact") == one["contact_id"] else {}
            text += message(mine.get("problem", "")) + _form(f'/support/{one["contact_id"]}', mine.get("support", one["support"]), mine,
                                                             '<button name="do" value="confirm" class="confirm">Confirm</button> <button name="do" value="no" formnovalidate class="quiet">Not used</button>')
        else:
            text += f'<p class="note">{escape(say("support_waits"))}</p>\n'
        text += "</div>\n"
    if may:
        mine = sent if sent and not sent.get("contact") else {}
        text += f'<details{" open" if mine else ""}><summary>Add a support note</summary>{message(mine.get("problem", ""))}' + _form(f"/clients/{client}/support", mine.get("support", ""), mine, "<button>Save the support note</button>") + "</details>\n"
    return text


def _form(address, support, sent, buttons):
    return f"""<form method="post" action="{address}" class="boxes"><p><label>What we need to do <input name="support" value="{escape(support)}" size="40" required></label> <span class="note">Only what we do, and never the reason.</span></p>
<p><label class="choice"><input type="checkbox" name="agreed" value="yes" required{" checked" if sent.get("agreed") == "yes" else ""}> The client agreed that we keep this note</label></p>
<p><label>Date the client agreed <input name="agreed_on" value="{escape(sent.get("agreed_on", ""))}" size="16" required></label></p>
<p>{buttons}</p></form>
"""


def to_confirm(waiting, names):
    """For Client Care, on "Please check"."""
    return "<h2>Support notes to confirm</h2>\n" + table(["Client", "Prepared", "From the contact"], [
        [f'<a href="/clients/{one["client_id"]}#support">{escape(names[one["client_id"]])}</a>', escape(one["support"]), f'{shown(one["date"], "date")}: {escape(one["words"])}'] for one in waiting], "Support notes to confirm") if waiting else ""
