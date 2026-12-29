"""The list of clients for an order that touches more than one, before anything is saved."""
from html import escape

from app.pages import day, message, table
from app.second import as_date


def body(order, names, chosen, what, due, problem=""):
    rows = [[f'<input type="checkbox" name="chosen" value="{client}"{" checked" if client in chosen else ""} aria-label="{escape(names[client])}">', f'<a href="/clients/{client}">{escape(names[client])}</a>', client] for client in order["clients"]]
    shown = day(due) if due and as_date(due) == due else due or ""
    return f"""<p class="note">You typed:</p>
<p><strong>{escape(order["typed"])}</strong></p>
<p>This order is for {len(order["clients"])} client{"" if len(order["clients"]) == 1 else "s"}. Nothing is saved yet. Take out who does not belong here.</p>
<p class="note">How I read your order: {escape(order["reading"])}</p>
{message(problem)}<form method="post" action="/orders/{order["id"]}">
{table(["Yes", "Client", "Client ID"], rows, "Clients")}
<p><label>Task <input name="what" value="{escape(what)}" size="40"></label> <label>Due <input name="due" value="{escape(shown)}" size="16"></label></p>
<p><button name="do" value="confirm">Add a task for each</button> <button name="do" value="no" class="quiet">Not used</button></p></form>
"""
