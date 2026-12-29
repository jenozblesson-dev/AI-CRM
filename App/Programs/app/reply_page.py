"""The page of a draft reply: what the client wrote, the draft, and for the adviser only, the rule and its document."""
from html import escape

from app.pages import message
from app.replies import PORTAL
from app.texts import say


def button(contact):
    return f'<form method="post" action="/contacts/{escape(contact)}/reply"><button class="quiet">Draft a reply</button></form>\n'


def body(draft, asked, how, where, words=None, problem=""):
    named = "".join(f"<li>Document {escape(one['document'])}, {escape(one['section'])}</li>\n" for one in draft["sources"] if "document" in one)
    problems = "".join(message(one["problem"]) for one in draft["sources"] if "problem" in one)
    rule = f'<h2>The rule behind it, for you only</h2>\n<p class="lines">{escape(draft["rule"])}</p>\n<ul>{named}</ul>\n' if draft["rule"] else ""
    return f"""{message(problem)}{problems}<h2>What the client wrote</h2>
<blockquote class="lines">{escape(asked)}</blockquote>
<h2>The draft</h2>
<form method="post" action="/replies/{draft["id"]}" class="boxes"><p>{escape(how)} to {escape(where or "no address on our record")}. {escape(say("portal_reply") if how == PORTAL else say("practice_outbox"))}</p>
<p><label>Reply<br><textarea name="words" rows="12" required>{escape(words or draft["words"])}</textarea></label></p>
<p class="buttons"><button name="do" value="send">{"Send it" if how == PORTAL else "Send to the practice outbox"}</button> <button name="do" value="no" class="quiet" formnovalidate>Not used</button></p></form>
{rule}"""
