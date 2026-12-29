"""The page "Messages": what waits for a click, and what went out."""
from html import escape

from app import messages
from app.pages import day, facts, table

NONE_WAITS, NONE_SENT = "No message waits for you.", "No message went out yet."


def body(waiting, sent):
    """waiting, sent: [(message, client)], the newest first."""
    text = "<h2>Waits for a click</h2>\n"
    text += table(["Message", "Application", "Client", "Why it waits", ""], [[_name(one), _application(one), escape(client["client_name"]), _reasons(one),
                  f'<a class="nowrap" href="/messages/{one["message_id"]}">Look at it</a>'] for one, client in waiting], "Waits for a click") if waiting else f"<p>{NONE_WAITS}</p>\n"
    text += "<h2>Went out</h2>\n<p>This is a practice outbox. No real message is ever sent.</p>\n"
    return text + (table(["Date", "Message", "Application", "Client", "How", "Sent by", ""], [[day(one["sent_on"]), _name(one), _application(one), escape(client["client_name"]), one["sent_how"],
                         escape(one["sent_by"]), f'<a class="nowrap" href="/messages/{one["message_id"]}">Read it</a>'] for one, client in sent], "Went out") if sent else f"<p>{NONE_SENT}</p>\n")


def _name(one):
    return f"{one['kind']}. {messages.KINDS[one['kind']]}" if one["kind"] in messages.KINDS else one["kind"]


def _application(one):
    return f'<a href="/applications/{one["application_id"]}">{one["application_id"]}</a>'


def _reasons(one):
    return "<br>".join(escape(line) for line in one["waits_because"].splitlines())


def notice(now):
    return f"<p><strong>{escape(now.notice)}</strong></p>\n" if now.notice else ""


def field(now, words, rows):
    """The words of a message: a box, or the fixed answer when only that can go out."""
    if now.only:
        return f'<div class="words">{escape(now.only)}</div>\n<input type="hidden" name="words" value="{escape(now.only)}">'
    return f'<p><label>Words of the message<textarea name="words" rows="{rows}">{escape(words)}</textarea></label></p>'


def item(one, client, may_send, now, message="", is_closed=False):
    """now: a writing.Now. is_closed: a person closed the application before the message about it goes out."""
    number = one["message_id"]
    about = [("Application", _application(one)), ("Client", escape(client["client_name"])), ("To", escape(one["sent_to"] or "No address")), ("How", one["sent_how"])]
    if one["message_state"] == messages.SENT:
        letter = f'<p><a href="/messages/{number}/letter" target="_blank">Open the letter</a></p>\n' if one["sent_how"] != messages.EMAIL else ""
        return message + facts([*about, ("Date sent", day(one["sent_on"])), ("Sent by", escape(one["sent_by"]))]) + f'<div class="words">{escape(one["words"])}</div>\n{letter}'
    if one["message_state"] == messages.NOT_SENT:
        return message + facts([*about, ("State", "A person decided not to send it")]) + f'<div class="words">{escape(one["words"])}</div>\n'
    about.append(("Why it waits", _reasons(one)))
    if not may_send:
        return message + facts(about) + f'<div class="words">{escape(one["words"])}</div>\n<p>It goes out by itself after the open question about this application is answered.</p>\n'
    send = f"""<button name="send" value="yes">{"Send this message and close the application" if one["kind"] == messages.CLOSED and not is_closed else "Send this message"}</button>\n""" if not now.only else ""
    return message + facts(about) + notice(now) + f"""<div class="words">{escape(one["words"])}</div>
<form method="post" action="/messages/{number}" class="row">{send}<button name="send" value="no" class="quiet">Do not send it</button></form>
"""


def write(application_id, client, now, words="", message=""):
    return message + facts([("Application", f'<a href="/applications/{application_id}">{application_id}</a>'), ("Client", escape(client["client_name"]))]) + notice(now) + f"""<form method="post" action="/applications/{application_id}/write">
{field(now, words, 14)}
<button>Send this message</button></form>
"""


def of_application(sent, emails):
    """For the Application page: messages and replies, the newest first. emails: what the client wrote, as the CRM holds it."""
    if not sent and not emails:
        return f"<p>{NONE_SENT}</p>\n"
    lines = [(one["sent_on"], place, _sent(one)) for place, one in enumerate(sent)]
    lines += [(one["date"], place + len(sent), f'<details><summary>{day(one["date"])}: The client wrote to us</summary><div class="words">{escape(one["what_was_said"])}</div></details>\n') for place, one in enumerate(emails)]
    return "".join(line for _, _, line in sorted(lines, key=lambda one: one[:2], reverse=True))


def _sent(one):
    return f'<details><summary>{day(one["sent_on"])}: {_name(one)}</summary><div class="words">{escape(one["words"])}</div></details>\n'
