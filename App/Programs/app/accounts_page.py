"""The accounts, for the Admin: add, move, lock, unlock, close, and a new password."""
from html import escape

from app.pages import message, table

STATES = {"Active": "Active", "Locked": "Locked by the Admin", "Closed": "Closed"}


def _select(name, choices, now):
    return f'<select name="{name}">' + "".join(f"<option{' selected' if one == now else ''}>{escape(one)}</option>" for one in choices) + "</select>"


def body(rows, jobs, teams, own, problem="", password=None, sent=None):
    """password: (sign-in name, the new password), which is shown only once. own: the sign-in name of the Admin, who cannot change this account here."""
    sent = sent or {}
    text = message(problem)
    if password:
        text += f'<p class="message" role="status">The password of {escape(password[0])} is <code>{escape(password[1])}</code>. It is shown only now. Write it down for this person.</p>\n'
    lines = []
    for row in rows:
        name, who = escape(row["name"]), f'<span class="unseen"> {escape(row["name"])}</span>'
        state = "Locked for a short time, after wrong passwords" if row["locked_out"] and row["status"] == "Active" else STATES.get(row["status"], row["status"])
        do = [("lock", "Lock"), ("close", "Close")] if row["status"] == "Active" else [("open", "Open again")]
        do += [("unlock", "Unlock")] if row["locked_out"] and row["status"] == "Active" else []
        do += [("password", "New password")] if row["status"] == "Active" else []
        buttons = " ".join(f'<button name="do" value="{one}" class="quiet">{words}{who}</button>' for one, words in do)
        change = "This is your own account." if row["name"] == own else f"""<form method="post" action="/accounts/{name}" class="buttons">{buttons}</form>
<details><summary>Move{who}</summary><form method="post" action="/accounts/{name}"><p><label>Job {_select("job", jobs, row["job"])}</label></p>
<p><label>Team {_select("team", teams, row["team"])}</label></p><button name="do" value="move">Move{who}</button></form></details>"""
        lines.append([name, escape(row["person"]), escape(row["job"]), escape(row["team"]), state, change])
    return text + table(["Sign-in name", "Person", "Job", "Team", "Status", "Change"], lines, "Accounts") + f"""<h2>Add an account</h2>
<form method="post" action="/accounts" class="boxes"><p><label>Sign-in name <input name="name" value="{escape(sent.get("name", ""))}" required></label><span class="note">Small letters and numbers</span></p>
<p><label>Name of the person <input name="person" value="{escape(sent.get("person", ""))}" required></label></p>
<p><label>Job {_select("job", jobs, sent.get("job"))}</label></p><p><label>Team {_select("team", teams, sent.get("team"))}</label></p>
<button>Add the account</button></form>
"""
