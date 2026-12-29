"""The page of the test copy: its date, the clock, and what became of each application."""
from html import escape

from app import checking, messages, recordpage
from app.pages import day, table


def body(copy, problem=""):
    text = "<p>The test copy holds the 26 practice applications and FW1016. You can move its clock to see reminders and other steps that need days to pass. The real data always stays on its own date.</p>\n"
    if copy.working:
        return text + '<p role="status">The test copy is working now. Open this page again in a moment.</p>\n'
    if copy.problem:
        text += f'<p class="message" role="alert">{escape(copy.problem)}</p>\n'
    if not copy.exists:
        return text + '<form method="post" action="/tests/copy/fill"><button>Make the test copy</button></form>\n'
    text += f"<p>Date in the test copy: <strong>{day(copy.today().isoformat())}</strong></p>\n{problem}"
    text += """<form method="post" action="/tests/copy/next"><button>Move to the next working day</button></form>
<form method="post" action="/tests/copy/date"><p><label>Or to a later day <input type="date" name="to" required></label></p><button>Move to this day</button></form>
<form method="post" action="/tests/copy/fill"><button>Start again on the first day</button></form>
"""
    parts = copy.parts()
    scans = ", ".join(parts.crm.not_confirmed())
    text += "<h2>Closed applications that are due for deletion</h2>\n" + recordpage.due_for_deletion(parts)
    return text + "<h2>Applications</h2>\n" + (f"<p>Waits in the CRM until a person confirms the scan: {scans}</p>\n" if scans else "") + _applications(parts)


def _applications(parts):
    questions, went_out, waits = {}, {}, {}
    for row in checking.open_ones(parts):
        questions.setdefault(row["application_id"], []).append(row["what"])
    for row in parts.database.rows("messages"):
        (went_out if row["message_state"] == messages.SENT else waits).setdefault(row["application_id"], []).append(row)
    rows = []
    for one in parts.database.rows("applications"):
        number, client = one["application_id"], parts.crm.client(one["client_id"])["client"]
        rows.append([f"{number}<br>{escape(client['client_name'])}, {one['client_id']}", escape(one["stage"]),
                     "".join(f'<details><summary>{day(row["sent_on"])}: {row["kind"]}</summary><div class="words">{escape(row["words"])}</div></details>' for row in went_out.get(number, ())) or "None",
                     "<br>".join([escape(what) for what in questions.get(number, ())] + [f"{row['kind']} waits: {escape(row['waits_because'])}" for row in waits.get(number, ()) if messages.can_be_sent(parts, row)]) or "Nothing"])
    return table(["Application", "Stage", "Messages that went out", "Waits for a person"], rows, "Applications in the test copy")
