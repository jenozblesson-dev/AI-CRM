"""The reports of the team leader. Every figure is counted by code from records.find, so it holds only what this person may see, and it is the same as in the Ask box."""
from collections import Counter
from datetime import date
from html import escape

from app.contacts import OPEN
from app.pages import day, shown_text
from app.possible import mark
from app.rules import TODAY

MONTHS = 13  # this month and the twelve before it


def months():
    """["2026-01", ...], the earliest first"""
    last = TODAY.year * 12 + TODAY.month - 1
    return [f"{one // 12}-{one % 12 + 1:02}" for one in range(last - MONTHS + 1, last + 1)]


def figures(records, attention, access):
    clients = {row["client_id"] for row in records.find("clients", access) if not mark(row)}  # a possible client is not in the reports
    contacts, listed = [row for row in records.find("contacts", access) if row["client_id"] in clients], months()
    recent = [row for row in contacts if row["date"][:7] in listed]
    payments = [(row["client_id"], f'{name} of {shown_text(row[amount], "money")} pounds', shown_text("On hold") if row["status"] == "On hold" else f"Asked for on {day(row[start])}")
                for part, name, amount, start, end in (("withdrawals", "Withdrawal", "amount_asked", "date_asked", "date_paid"), ("transfers", "Transfer", "amount", "papers_received", "date_finished"))
                for row in records.find(part, access) if not row[end] and row["client_id"] in clients]
    return {"late": sorted(((fact.client, fact.number or 1) for fact in attention.promises(access) if fact.client in clients), key=lambda one: -one[1]), "payments": payments,
            "tasks": sum(row["status"] == OPEN and row["client_id"] in {*clients, None} for row in records.find("tasks", access)),
            "reasons": Counter(row["reason"] or "Not confirmed yet" for row in recent).most_common(), "months": [(one, sum(row["date"][:7] == one for row in recent)) for one in listed]}


def body(found, clients):
    """clients: {client ID: (name, who looks after the client)}"""
    def line(client, words, more):
        name, adviser = clients[client]
        return f'<li><a href="/clients/{client}">{escape(name)}</a>: {escape(words)}<br><span class="note">{escape(more or f"Looked after by {adviser or "nobody yet"}")}</span></li>\n'
    late = "".join(line(client, str(count), "") for client, count in found["late"])
    payments = "".join(line(*one) for one in found["payments"])
    names = [(f"{date.fromisoformat(f'{one}-01'):%B %Y}", count) for one, count in found["months"]]
    return f"""<p class="note">Up to {day(TODAY.isoformat())}. For another figure, type a question in the search bar.</p>
<div class="reports"><section class="box"><h2>Call backs promised and not made</h2>{_list(late)}</section>
<section class="box"><h2>Payments not finished</h2>{_list(payments)}</section>
<section class="box"><h2>Reasons for contact since {names[0][0]}</h2>{_bars(found["reasons"], "Reason")}</section>
<section class="box"><h2>Contacts by month</h2>{_bars(names, "Month")}</section></div>
"""


def _list(lines):
    return f'<ul class="items">{lines}</ul>' if lines else "<p>None.</p>"


def _bars(rows, name):
    """The number stands beside each bar, so the bar is only a help for the eye."""
    most = max((count for _, count in rows), default=0) or 1
    lines = "".join(f'<tr><th scope="row">{escape(words)}</th><td><svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true"><rect width="{100 * count / most:.1f}" height="10" rx="1"/></svg> {count}</td></tr>\n' for words, count in rows)
    return f'<table class="bars"><thead class="unseen"><tr><th scope="col">{name}</th><th scope="col">Contacts</th></tr></thead><tbody>{lines}</tbody></table>'
