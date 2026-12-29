"""The Record page: who asked, opened or changed what."""
from html import escape
from urllib.parse import urlencode

from app.log import AML
from app.pages import day, message, table
from app.texts import say

ON_A_PAGE = 100
HEADING = ["No.", "When", "Who", "What", "Client", "Details", "Old value", "New value"]


def seen_by(rows, may, is_mlro, client="", hidden=()):
    """The rows for one reader, each as this person may see it. The MLRO sees only the questions about AML information, and nobody else can read those."""
    for row in rows:
        if is_mlro:
            if row["groups"] == AML:
                yield row
        elif row["groups"] == AML:  # also the client is left out, because it would say too much
            yield row | {"what": say("hidden_aml_question"), "client_id": None, "details": "", "old": None, "new": None}
        elif not set(row["groups"] or "") <= may.groups:
            yield row | {"details": say("details_not_open"), "old": None, "new": None}
        elif row["client_id"] in hidden:  # a possible client
            yield row | {"details": say("details_not_open"), "old": None, "new": None}
        elif may.one_at_a_time and row["client_id"] and row["client_id"] != client:
            yield row | {"details": say("choose_one_client"), "old": None, "new": None}
        else:
            yield row


def body(rows, first_change, who="", client="", start="", end="", number=1):
    """rows: as seen_by gives them, the oldest first."""
    people = sorted({row["who"] for row in rows if row["who"]})
    if who:
        rows = [row for row in rows if row["who"] == who]
    if client:
        rows = [row for row in rows if row["client_id"] == client]
    rows = [row for row in rows if (not start or (row["happened_at"] or "")[:10] >= start) and (not end or (row["happened_at"] or "")[:10] <= end)][::-1]
    pages = max(-(-len(rows) // ON_A_PAGE), 1)
    number = min(max(number, 1), pages)
    shown = [[str(row["id"]), f'<span class="nowrap">{day(row["happened_at"]) if row["happened_at"] else ""}</span>', escape(row["who"] or ""), escape(row["what"] or ""), escape(row["client_id"] or ""), escape(row["details"] or ""), escape(row["old"] or ""), escape(row["new"] or "")]
             for row in rows[(number - 1) * ON_A_PAGE:number * ON_A_PAGE]]
    asked = {"who": who, "client": client, "start": start, "end": end}
    links = " ".join(f"<strong>{n}</strong>" if n == number else f'<a href="/record?{escape(urlencode(asked | {"page": n}))}">{n}</a>' for n in range(1, pages + 1))
    options = "".join(f"<option{' selected' if one == who else ''}>{escape(one)}</option>" for one in people)
    return (message(say("record_changed", number=first_change)) if first_change else f"<p>{say('record_complete')}</p>\n") + f"""<p>{say('record_limit')}</p>
<form method="get" action="/record" class="bar">
<label>Who <select name="who"><option value="">Everyone</option>{options}</select></label>
<label>Client number <input name="client" size="10" value="{escape(client)}"></label>
<label>From <input type="date" name="start" value="{escape(start)}"></label>
<label>To <input type="date" name="end" value="{escape(end)}"></label>
<button>Show</button></form>
<p>{len(rows)} entr{'y' if len(rows) == 1 else 'ies'}, the newest first</p>
""" + (table(HEADING, shown, "Record") if shown else "") + (f"<p>Page {links}</p>\n" if pages > 1 else "")
