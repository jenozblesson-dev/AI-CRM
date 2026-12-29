"""The frame of every page: the header, the tabs and the look that all staff tools share (static/staff.css)."""
from html import escape
from pathlib import Path

from app.possible import NotShown

STATIC = Path(__file__).parent / "static"
MADE_UP = "Made-up company and data. Personal project."
# The browser itself refuses anything from another address, so nothing can come from the internet
ONLY_OURS = "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self'; frame-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
NOT_RECORDED = "Not recorded"
NONE = ' class="none"'  # an empty value looks lighter than a real one


def page(title, body, account=None, tabs=(), tab="", find="", add="", top="", heading=True, style=""):
    """find: the search bar. add: the list under "Add" and other lists of the header. top: an alert above the page. heading: false when the body has its own h1. style: one more style file of ours."""
    sign_out = '<form method="post" action="/sign-out"><button class="quiet">Sign out</button></form>'
    who = f'<div class="who">{escape(account["person"])}<span>{escape(account["job"])}</span></div>{sign_out}<button id="open" type="button" aria-expanded="false" aria-controls="pages">Menu</button>' if account else ""
    links = "".join(f'<a href="{address}"{" aria-current=page" if address == tab else ""}>{escape(name)}{f'<span class="count">{count}<span class="unseen"> waiting</span></span>' if count else ""}</a>' for address, name, count in tabs)
    me = f'<div class="me"><strong>{escape(account["person"])}</strong><br><span class="note">{escape(account["job"])}</span>{sign_out}</div>' if account else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title><link rel="stylesheet" href="/static/base.css"><link rel="stylesheet" href="/static/staff.css"><link rel="stylesheet" href="/static/crm.css">{f'<link rel="stylesheet" href="{style}">' if style else ""}<link rel="icon" href="/static/logo.svg"><script src="/static/staff.js" defer></script><script src="/static/frame.js" defer></script></head><body>
<a class="skip" href="#main">Go to the content</a>
<header><a class="brand" href="/"><span class="logo"></span><span><strong>Fernhaven Wealth</strong><span>CRM</span></span></a>{find}{add}{who}</header>
<div class="desk{"" if links else " alone"}">{f'<nav class="menu" id="pages" aria-label="Pages">{links}{me}</nav>' if links else ""}
<main id="main" tabindex="-1">{top}
{f"<h1>{escape(title)}</h1>" if heading else ""}
{body}</main></div>
<footer>{MADE_UP}</footer></body></html>"""


def sign_in(wrong=""):
    """The sign-in page that all tools of the company share, with styles of its own. wrong: the message after a wrong try."""
    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in - CRM</title>
<link rel="stylesheet" href="/static/sign-in.css"><link rel="icon" href="/static/logo.svg">
</head>
<body>
<div class="back" aria-hidden="true"><svg viewBox="80 40 132 180"><path class="stem" d="M92 212V96C92 66 112 48 146 48H204C204 78 184 96 152 96H122V212Z"/><path class="fern" d="M134 158C134 132 150 116 176 116H190C190 142 174 158 148 158Z"/></svg></div>
<div class="top"><svg viewBox="0 0 256 256" aria-hidden="true"><rect width="256" height="256" rx="58" fill="#1f5b3f"/><g transform="translate(-14 -2)"><path d="M92 212V96C92 66 112 48 146 48H204C204 78 184 96 152 96H122V212Z" fill="#fff"/><path d="M134 158C134 132 150 116 176 116H190C190 142 174 158 148 158Z" fill="#8fd0ae"/></g></svg><strong>Fernhaven Wealth</strong></div>
<main class="gate first"><div class="hello"><h2>Every client, call and paper in one place</h2></div><form class="leaf" method="post" action="/sign-in">
<h1>CRM</h1>
{f'<p class="wrong" role="alert">{escape(wrong)}</p>' if wrong else ""}
<label>Sign-in name<input name="name" required autofocus autocomplete="username"></label>
<div class="pass"><label>Password<input id="password" name="password" type="password" required autocomplete="current-password"></label><button type="button" id="show" hidden>Show</button></div>
<button class="go">Sign in</button>
</form></main>
<footer class="foot"><p>Made-up company and data. Personal project.</p></footer>
<script src="/static/sign-in.js"></script>
</body>
</html>"""


def face(name):
    """The first letters of a name in a circle. Only a help for the eye, because the name stands beside it."""
    letters = [word[0] for word in name.removeprefix("The ").replace("-", " ").split() if word[0].isupper()][:2]
    return f'<span class="face" aria-hidden="true">{escape("".join(letters))}</span>'


def card(name, count, lines, nothing, foot=""):
    """A box on the right of the client page that opens and closes. The lines are safe HTML."""
    return f'<details class="box card"{" open" if count else ""}><summary><h2>{escape(name)} ({count})</h2></summary>{f"<ul>{lines}</ul>" if count else f"<p>{nothing}</p>"}{foot}</details>\n'


def table(heading, rows, label=""):
    """The cells in the rows are already safe HTML. A wide list gets a label, and then the keyboard can scroll it."""
    heads = "".join(f'<th scope="col">{escape(h)}</th>' for h in heading)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>\n" for row in rows)
    region = f' tabindex="0" role="region" aria-label="{escape(label)}"' if label else ""
    return f'<div class="wide"{region}><table class="list"><thead><tr>{heads}</tr></thead>\n<tbody>{body}</tbody></table></div>\n'


def facts(rows, look="facts"):
    """Names and values. The values are already safe HTML."""
    return f'<dl class="{look}">' + "".join(f"<dt>{escape(name)}</dt><dd{NONE if value == NOT_RECORDED else ""}>{value}</dd>\n" for name, value in rows) + "</dl>\n"


def message(text):
    return f'<p class="message" role="alert">{escape(text)}</p>\n' if text else ""


def shown(value, kind="text"):
    """One value as safe HTML."""
    return escape(shown_text(value, kind))


def shown_text(value, kind="text"):
    """One value as a person reads it. An empty one is shown as such, and never guessed."""
    if value is None or value == "":
        return NOT_RECORDED
    if value == "On hold":
        return "On hold. Reason not shown."
    if isinstance(value, NotShown):
        return str(value)
    if kind == "date":
        return day(value)
    if kind in ("money", "number"):
        return f"{value:,}"
    return str(value)


def day(text):
    """2027-01-04 becomes 4 January 2027, and with a time also the time: 4 January 2027, 09:14."""
    text, _, time = text.partition("T")
    year, month, number = text.split("-")
    names = "January February March April May June July August September October November December".split()
    return f"{int(number)} {names[int(month) - 1]} {year}" + (f", {time[:5]}" if time else "")
