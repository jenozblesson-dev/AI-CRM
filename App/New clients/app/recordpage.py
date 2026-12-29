"""The page "Record": who asked, saw, sent or changed what. Only the Head of Compliance sees it."""
from datetime import date
from html import escape
from urllib.parse import urlencode

from app import closing, log, rules, texts
from app.pages import day, message, shown, table

ADDRESS, OLD_ONES = "/record", "/record/due-for-deletion"
MOST = 100  # entries on one page
NONE_FITS = "<p>No entry fits.</p>\n"
CHANGED = "The record was changed outside this tool. The first entry affected is number {}."
ABOUT = """<details><summary>What is not in the record</summary>
<p>An entry holds no names of clients, no values and no words of a message. They stay in the application, with their own access.</p>
</details>
"""


def select(everything, asked, numbers=("application",)):
    """The filters of the address, and the entries that fit, the newest first. asked: application, who, from and to, and before for the older entries. numbers: where the number in the filter may stand."""
    given = {"application": asked.get("application", "").strip().upper(), "who": asked.get("who", ""), "from": _day(asked.get("from", "")), "to": _day(asked.get("to", ""))}
    found = [one for one in reversed(everything) if (not given["application"] or given["application"] in [one[name] for name in numbers]) and (not given["who"] or one["who"] == given["who"])
             and (not given["from"] or _day_of(one) >= given["from"]) and (not given["to"] or _day_of(one) <= given["to"])]
    before = int(asked["before"]) if asked.get("before", "").isdecimal() else None
    return given, len(found), [one for one in found if before is None or one["id"] < before]


def older(address, given, left):
    return f'<p><a href="{address}?{escape(urlencode(given | {"before": left[MOST - 1]["id"]}))}">Older entries</a></p>\n' if len(left) > MOST else ""


def body(parts, asked):
    everything = log.entries(parts.database)
    given, count, left = select(everything, asked, ("application", "client"))
    place = log.first_changed(parts.database)
    text = message(CHANGED.format(place)) if place else ""
    text += f"<p>{escape(texts.write('never_shown_here', parts.today()))}</p>\n" + filters(ADDRESS, "Application or client number", given, everything)
    text += f'<p><a href="{OLD_ONES}">Closed applications that are due for deletion</a></p>\n' + ABOUT
    if not left:
        return text + NONE_FITS
    text += f"<p>{count} {'entry' if count == 1 else 'entries'}, the newest first. Nobody can change or delete an entry in this tool.</p>\n"
    return text + table(["Entry", "Time", "Application", "Step", "Done by", "Company documents"], [_line(one) for one in left[:MOST]], "Record") + older(ADDRESS, given, left)


def filters(address, number, given, everything):
    """number: what can be typed into the first field."""
    options = "".join(f'<option{" selected" if one == given["who"] else ""}>{escape(one)}</option>' for one in sorted({one["who"] for one in everything}))
    return f"""<form class="bar" action="{address}"><label>{number}<input name="application" size="10" value="{escape(given["application"])}"></label>
<label>Person, or what did it <select name="who"><option value="">Everyone</option>{options}</select></label>
<label>From<input type="date" name="from" value="{given["from"]}"></label><label>To<input type="date" name="to" value="{given["to"]}"></label>
<button>Show</button><a href="{address}">Show everything</a></form>
"""


def _line(one):
    number = one["application"]
    about = f'<a href="/applications/{number}">{number}</a><br>{one["client"]}' if number else ""
    documents = "<br>".join(f"{escape(name)}, version {escape(version)}" for name, version in sorted(one["documents"].items()))
    return [str(one["id"]), when(one), about,
            escape(one["step"]) + (f'<br><span class="note">{escape(one["details"])}</span>' if one["details"] else ""), escape(one["who"]), documents]


def when(one):
    clock = one["at"].partition(" ")[2]
    return f'<span class="nowrap">{day(_day_of(one))}</span>' + (f"<br>{clock}" if clock else "")


def _day_of(one):
    return one["at"].partition(" ")[0]


def _day(text):
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return ""


def due_for_deletion(parts):
    """Closed applications that were kept long enough (REC-03, document 18). A person deletes them."""
    rows = closing.kept_long_enough(parts)
    months = rules.value("keep_closed", parts.today())
    text = f"<p>Document {rules.document('keep_closed')}: an application that did not go ahead is kept for {months} months. This tool deletes nothing. A person decides, and deletes it in each system.</p>\n"
    if not rows:
        return text + "<p>No closed application is that old.</p>\n"
    return text + table(["Application", "Client", "Closed on", "Reason"], [[row["application_id"], row["client_id"], shown(row["closed_on"], "date"), escape(row["closed_because"])] for row in rows], "Due for deletion")
