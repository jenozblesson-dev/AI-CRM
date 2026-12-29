"""The page "Reserved entries", only for the MLRO and the Senior AML Analyst. For everyone else this address does not exist."""
from html import escape

from app import checking, reserve
from app.pages import day, message, table
from app.recordpage import MOST, NONE_FITS, filters, older, select, when

ADDRESS = "/reserved-entries"
SEEN_ADDRESS = ADDRESS + "/{entry}/seen"
CHANGED = "The reserved entries were changed outside this tool. The first entry affected is number {}."
ABOUT = """<p>These steps stand only here, for every application. Only the MLRO and the Senior AML Analyst can read them, and each time one of you opens this page is an entry too.</p>
<p>An entry says who, when, which application, which question and which button. It holds no reason and no words of a client. It is not the internal report.</p>
"""


def body(parts, asked):
    everything = reserve.entries(parts.database)
    given, _, left = select(everything, asked)
    place = reserve.first_changed(parts.database)
    text = (message(CHANGED.format(place)) if place else "") + not_seen(everything) + ABOUT + filters(ADDRESS, "Application number", given, everything)
    if not left:
        return text + NONE_FITS
    return text + table(["Entry", "Time", "Application", "Question", "Step", "Button", "Done by"], [_line(one) for one in left[:MOST]], "Reserved entries") + older(ADDRESS, given, left)


# "Pass to the AML team", until one of the two readers says that they have seen it

def _to_see(everything):
    seen = {one["about_entry"] for one in everything if one["step"] == reserve.SEEN}
    return [one for one in everything if one["button"] == checking.TO_THE_AML_TEAM.button and str(one["id"]) not in seen]


def not_seen(everything):
    left = _to_see(everything)
    if not left:
        return ""
    return "<h2>Passed to you by a person</h2>\n<p>Speak to the person, also when nobody phoned.</p>\n" + '<ol class="needs">\n' + "".join(f"""<li class="need"><form method="post" action="{SEEN_ADDRESS.format(entry=one["id"])}">
<a href="/applications/{one["application"]}">{one["application"]}</a>: {escape(one["who"])} clicked "{escape(one["button"])}" on {_at(one["at"])}.
<button class="quiet" aria-label="Seen: {one["application"]}, {escape(one["who"])}">Seen</button></form></li>
""" for one in left) + "</ol>\n"


def seen(parts, number, who):
    """False when there is no such line. A second click changes nothing."""
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        everything = reserve.entries_in(db)
        one = next((one for one in everything if str(one["id"]) == number and one["button"] == checking.TO_THE_AML_TEAM.button), None)
        if one and one in _to_see(everything):
            reserve.add(parts, db, reserve.SEEN, who, one["application"], about_entry=one["id"])
    return one is not None


def _at(moment):
    """The day and the time in a sentence, without the seconds."""
    date, _, clock = moment.partition(" ")
    return f"{day(date)}, {':'.join(clock.split(':')[:2])}"


def _more(one):
    """The facts that only some steps have."""
    if one["pass_number"]:
        return f"Pass number {one['pass_number']}"
    if one["phoned_at"]:
        return f"{one['phoned_by']} phoned {one['spoke_to']}, {_at(one['phoned_at'])}"
    return f"Entry {one['about_entry']}" if one["about_entry"] else ""


def _line(one):
    number = one["application"]
    question = f'{escape(one["kind"])}<br><span class="note">{one["question"]}</span>' if one["question"] else ""
    return [str(one["id"]), when(one), f'<a href="/applications/{number}">{number}</a>' if number else "", question, escape(one["step"]) + (f'<br><span class="note">{escape(more)}</span>' if (more := _more(one)) else ""), escape(one["button"]), escape(one["who"])]
