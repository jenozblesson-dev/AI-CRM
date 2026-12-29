"""The Tests page of the Head of New Business: start a run on the practice set, and read the report."""
from html import escape
from urllib.parse import quote

from app import report
from app.pages import facts, table

BUTTONS = {"forms": "Read the practice forms", "prepared": "Prepare answers and new details", "fixed": "Check the fixed rules", "checks": "Run the fixed checks"}


def body(runs, name):
    names = runs.names()
    text = "<p>No real application is touched by these tests. They use made-up practice applications, and compare each part with the right answer.</p>\n<ul class='points'>"
    for one in ("The 26 practice forms and the 6 scanned forms of the CRM are read by the AI model. This can take an hour.", "The answers and new details of 6 practice replies are prepared by the AI model. A person reads them.",
                "The 26 practice applications and 20 replies go through the fixed rules: what is missing, the messages, and if an account opens. No AI model is needed, and it takes a few minutes.",
                "The fixed checks are run by code, on a copy of this tool. No AI model is needed, and it takes some minutes."):
        text += f"<li>{one}</li>\n"
    text += '</ul>\n<p><a href="/tests/copy">Open the test copy with its own clock</a></p>\n'
    if runs.running:
        text += '<p role="status">A run is going on now. Open this page again to see how far it is.</p>\n'
    else:
        text += '<form method="post" action="/tests" class="row">' + " ".join(f'<button name="what" value="{what}">{words}</button>' for what, words in BUTTONS.items()) + "</form>\n"
    run = runs.load(name or (names[0] if names else ""))
    if not run:
        return text
    if len(names) > 1:
        text += "<p>All runs: " + ", ".join(f'<a href="/tests?run={quote(one)}">{escape(one)}</a>' for one in names) + "</p>\n"
    return text + "<h2>Report</h2>\n" + "".join(map(_shown, report.parts(run, runs.running == run["name"]))) + f'<p><a href="/tests/report.pdf?run={quote(run["name"])}">Save this report as a PDF</a></p>\n'


def _shown(part):
    kind, *more = part
    if kind == report.WORDS:
        return f"<p>{escape(more[0])}</p>\n"
    if kind == report.HEADING:
        return f"<h3>{escape(more[0])}</h3>\n"
    if kind == report.FACTS:
        return facts([(name, _lines(value)) for name, value in more[0]])
    heading, rows, label = more
    return table(heading, [[_cell(cell) for cell in row] for row in rows], label)


def _cell(cell):
    if isinstance(cell, report.Strong):
        return f"<strong>{escape(cell.words)}</strong>"
    if isinstance(cell, report.Fold):
        return f"<details><summary>{escape(cell.short)}</summary>{_lines(cell.words)}</details>"
    return _lines(cell)


def _lines(words):
    return f'<span class="lines">{escape(words)}</span>' if "\n" in words else escape(words)
