"""The Today list, the summary before a call, and the question if two records belong to one person."""
from html import escape

from app.pages import day, message
from app.texts import say


def _links(fact):
    return ", ".join(f'<a href="{escape(address)}">{escape(name)}</a>' for name, address in fact.sources)


def today(items, lines, names):
    """items: [(what the rule looks for, fact)]. lines: the words for each."""
    if not items:
        return '<section class="green"><p class="over">Today</p><p class="main">Nothing needs attention today.</p></section>\n'
    (what, fact), line = items[0], lines[0]
    first = f"""<section class="green"><p class="over">Most urgent today: {escape(what[0].lower() + what[1:])}</p><p class="main">{escape(names[fact.client])}</p><p>{escape(line)} <span class="found-in">Source: {_links(fact)}</span></p>
<div class="acts"><a class="button" href="/clients/{fact.client}">Open the client</a></div></section>
"""
    rest = "".join(f'<li><div><strong><a href="/clients/{fact.client}">{escape(names[fact.client])}</a></strong> <span class="tag{" late" if fact.not_done else ""}">{escape(what)}</span><p>{escape(line)} <span class="found-in">Source: {_links(fact)}</span></p></div><a class="button quiet" href="/clients/{fact.client}" aria-label="Open {escape(names[fact.client])}">Open</a></li>\n' for (what, fact), line in zip(items[1:], lines[1:]))
    return first + (f'<section class="rest"><h2>Next</h2><ul class="rows">{rest}</ul></section>\n' if rest else "")


def summary(facts, lines):
    return '<ul class="before">' + "".join(f'<li>{escape(line)} <span class="found-in">Source: {_links(fact)}</span></li>\n' for fact, line in zip(facts, lines)) + "</ul>\n" if facts else "<p>We have no contact, late payment or task for this client.</p>\n"


def with_the_ai(address, body):
    """The facts are there at once. attention.js puts the lines of the AI in their place when they are written."""
    return f'<div data-lines="{address}">{body}</div>\n<script src="/static/attention.js" defer></script>\n'


def complaints(rows):
    """rows: the open complaints, each only with what this person may see."""
    if not rows:
        return f"<p>{escape(say('no_open_complaint'))}</p>\n"
    return "".join(f"<p><strong>{escape(say('open_complaint'))}</strong>" + ("" if "handler" not in row else f" {escape(say('complaint_handled_by', who=row['handler']) if row['handler'] else say('complaint_without_handler'))}") + "</p>\n" for row in rows)


def needs_attention(client, waits, same, may_decide, sent):
    """waits and same: from Pairs.of. sent: what was typed and why it was refused, or an empty dict. Late tasks stand under "Coming up", and the complaint in a box of its own."""
    text = ""
    for other, name, _ in waits:
        text += f'<p><strong>{escape(say("same_person", who=f"{name} ({other})"))}</strong> <a href="/clients/{other}">Open {other}</a></p>\n'
        text += _decide(client, other, ("same", "different"), sent) if may_decide else ""
    for other, name, one in same:
        text += f'<p>The same person as <a href="/clients/{other}">{escape(name)} ({other})</a>. {escape(one["reason"])}. Decided by {escape(one["decided_by"])} on {day(one["decided_on"])}. The two records stay separate.</p>\n'
        text += f"<details><summary>This is wrong</summary>{_decide(client, other, ('different',), sent)}</details>\n" if may_decide else ""
    return f'<section class="box warn"><h2>Needs attention</h2>{text}</section>\n' if text else ""


def complaint(client):
    """The box fills itself after the page has opened, because the complaints agent can take some seconds."""
    link = f"/clients/{client}/complaint"
    return '<section class="box"><h2>Open complaints</h2>' + with_the_ai(link, f'<p><a href="{link}">See if there is an open complaint</a></p>\n') + "</section>\n"


def _decide(client, other, choices, sent):
    mine = sent if sent.get("other") == other else {}
    buttons = " ".join(f'<button name="decision" value="{one}" class="quiet">{one.capitalize()} person</button>' for one in choices)
    return message(mine.get("problem", "")) + f"""<form method="post" action="/clients/{client}/same" class="boxes"><input type="hidden" name="other" value="{other}">
<p><label>Why? <input name="reason" value="{escape(mine.get("reason", ""))}" size="50" maxlength="300" required></label></p><p>{buttons}</p></form>
"""
