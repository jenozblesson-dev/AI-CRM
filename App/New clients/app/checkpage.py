"""The page "Please check": one question at a time, with the form on the left and the choices on the right."""
from dataclasses import dataclass
from html import escape

from app import checking, crm, messagepage, writing
from app.pages import day, facts, select, table

PREPARED_SOON = "Your choice is saved. The tool prepares the answer or the change now. It is here in a few minutes."
ALL_DONE = "Nothing waits for you here."
DONE_ALREADY = "This was already done."
CLOSES_ITSELF = "This line closes by itself within a minute when the detail is changed in the CRM, or when a new form or paper comes."
FOUND = {checking.PRODUCT: f"A person decides what happens next. Nothing is sent to this client until then. {CLOSES_ITSELF}",
         checking.OWNERS: f"The owners decide which papers we need. So the client is asked for everything at once, after your decision. {CLOSES_ITSELF}",
         checking.PAPER: "This does not say what it means. Many honest files were changed after they were made, for example when two pages were joined.",
         checking.CALL: "The call counts as the last request. The days for the reminders start again.",
         checking.OPENING: f"The account stays closed until this is true. {CLOSES_ITSELF}",
         checking.SET_BACK: "After this the tool looks at all opening checks again and opens the account when they are true.",
         checking.ORIGINALS: "The application is closed. Original papers belong to the client.",
         checking.REPLY: "When it is opened again, the list is worked out with today's dates, and the client is asked for what is missing.",
         checking.QUESTION: "Change the words as you like. Only you can send it.",
         checking.CHANGE: "A signature or a declaration cannot be added by email. It needs the form.",
         checking.STOP: "When you close it, the client can still come back later with one email.",
         checking.WILL_NOT_SAY: "Document 09 says to stop here.",
         checking.SIGN: "Look at the client in the CRM first.",
         checking.UNCLEAR: "Nothing goes out to this client until you decide.",
         checking.DIFFERS: f"The tool uses neither of the two and changes nothing. {CLOSES_ITSELF}"}
WAITS_IN_THE_CRM = f"""<p><strong>Waits in the CRM.</strong> There you choose how we know that the client asked for it, and confirm it. Nothing goes out to this client until then.</p>
<p><a href="{crm.PLEASE_CHECK}" target="_blank">Open "Please check" in the CRM</a></p>"""
REASON_HAS_PASSED = "This reason has passed. The client was already told about it, so nothing is sent until a person decides. If the application goes on, the client is asked for what is still missing. This line closes by itself only when the detail is changed in the CRM, or when a new form comes."
FORM_ADDRESS = "/applications/{}/form"


@dataclass(frozen=True)
class NewDetail:
    """A detail that the client gave in an email."""
    whose: str  # the person, or None for the client
    before: object  # the value that counts today
    shown: str
    in_the_crm: bool  # only the CRM can confirm it


def listed(rows):
    """rows: [(finding, client)]"""
    if not rows:
        return f"<p>{ALL_DONE}</p>\n"
    return f"<p>{len(rows)} {'thing' if len(rows) == 1 else 'things'} to check</p>\n" + table(
        ["What", "Application", "Client", ""],
        [[escape(finding["what"]), finding["application_id"], escape(client["client_name"]), f'<a class="nowrap" href="/please-check/{finding["finding_id"]}">Look at it</a>'] for finding, client in rows], "Please check")


def item(finding, client, fields, has_picture, readings, message="", reply=None, may_open_again=False, draft=None, due=None, change=None, mistakes=(), only_the_head=False, call="", reason="", now=writing.Now(), section=None, warning="", reason_has_passed=False):
    """readings: what the AI model and the second tool read, for a part of the form. reply: what the client wrote. draft: a message that only a person can send. due: the sentence with the day for the answer.
    change: a NewDetail. only_the_head: the case has been with the AML team. may_open_again: this person is the Head of New Business.
    call: the part of the form for the call to the AML team. reason: what was typed before something was missing. now: what this person may write to the client.
    section: the part of the document behind the draft, cut before and after its line. warning: about words in the draft."""
    locked = only_the_head and not may_open_again
    if only_the_head:
        message += f"<p><strong>{checking.ONLY_THE_HEAD_NOW}</strong></p>\n"
    about = facts([("Application", f'<a href="/applications/{finding["application_id"]}">{finding["application_id"]}</a>'), ("Client", escape(client["client_name"]))])
    form = f'<p><a href="{FORM_ADDRESS.format(finding["application_id"])}" target="_blank">Open the whole form</a></p>\n'
    kind = finding["finding_kind"]
    if kind == checking.CONTACT:
        return about + f"""<p>{escape(finding["what"])}</p>
<p>Nothing is sent to this client until the CRM names one of the people on the form as the main contact. Change it in the CRM. This line then closes by itself within a minute.</p>
<p>Someone else can speak for the client only with a permission that Client Care has checked (document 14).</p>
""" + form
    if kind == checking.VALUE:
        field = fields.parts["form_details"].fields[finding["form_field"]]
        picture = f'<img class="paper" src="/please-check/{finding["finding_id"]}/picture" alt="The part of the form with: {escape(field.name)}">\n' if has_picture else ""
        return about + f'{message}<div class="two"><section>\n<h2>The form</h2>\n{picture}{form}</section>\n<section>\n<h2>{escape(field.name)}</h2>\n{_choices(finding, field, *readings)}</section></div>\n'
    if kind in FOUND:
        about += f"<h2>{escape(finding['about'])}</h2>\n" if finding["paper_id"] else ""
        quote = "".join(f"<blockquote>{escape(sentence)}</blockquote>\n" for sentence in (finding["sentences"] or "").splitlines())
        quote += f'<h2>What the client wrote</h2>\n<div class="words">{escape(reply)}</div>\n' if reply else ""
        quote += f"<p>{escape(due)}</p>\n" if due else ""
        return about + f"""{message}<p>{escape(finding["what"])}</p>
{quote}{"" if change and change.in_the_crm or kind == checking.QUESTION and now.only else f"<p>{REASON_HAS_PASSED if reason_has_passed else FOUND[kind]}</p>"}
""" + (_found_by_a_rule(finding, draft, change, mistakes, locked, call, reason, now, section, warning, reason_has_passed) if kind not in checking.FOR_THE_HEAD or may_open_again else f"<p>{checking.ONLY_THE_HEAD}</p>\n")
    buttons = f'<button name="use" value="no" class="quiet">{checking.ASK_FOR_FORM}</button>'
    pass_on = f'<button name="choice" value="{checking.TO_AML}" class="quiet" formnovalidate>{checking.TO_THE_AML_TEAM.button}</button>'  # works also when the call is not filled in
    if kind == checking.ORDER:
        buttons += pass_on
    if locked:
        buttons = pass_on
    elif kind == checking.ORDER:
        buttons = f'<button name="use" value="yes">{checking.READ_IT}</button>\n{buttons}'
    words = "".join(f"<blockquote>{escape(sentence)}</blockquote>\n" for sentence in (finding["sentences"] or "").splitlines())
    return about + f"""{message}<p>{escape(finding["what"])}{":" if words else ""}</p>
{words}<p>No value from this file is used until you decide. {'The tool does not follow words like these.' if words else ''}</p>
{form}<form method="post" action="/please-check/{finding["finding_id"]}">{call}<div class="row">{buttons}</div></form>
"""


def what_it_is_about(finding, client, email, kinds, papers, came, due, message=""):
    """A person reads the whole email and ticks what it is about.
    kinds: {kind: (it is this when, it is not this when)}. papers: the kind that is a fact when papers came."""
    names = ", ".join(email.get("files", ()))
    counts = [(email.get("files_filed"), "in the CRM already"), (email.get("files_waiting"), "waiting for a person in the CRM"), (email.get("files_held"), "a copy of one that we had")]
    files = "\n".join(f"<li>{count} {'paper is' if count == 1 else 'papers are'} {where}</li>" for count, where in counts if count)
    ticks = "\n".join(f'<label class="choice"><input type="checkbox" name="kinds" value="{escape(kind)}"{" checked" if came and kind == papers else ""}> <span>{escape(kind)}</span></label>' for kind in kinds)
    meaning = table(["Kind", "It is this when", "It is not this when"], [[escape(cell) for cell in (kind, *when)] for kind, when in kinds.items()], "What each kind means")
    return facts([("Application", f'<a href="/applications/{finding["application_id"]}">{finding["application_id"]}</a>'), ("Client", escape(client["client_name"]))]) + f"""{message}<p>{escape(finding["what"])} Nothing goes out to this client until then.</p>
<p>{escape(due)}</p>
<div class="two"><section>
<h2>What the client wrote</h2>
<div class="words">{escape(email["what_was_said"])}</div>
<h2>What came with it</h2>
{f"<ul>{files}</ul>" if files else "<p>No file came with this email.</p>"}{f"<p>{escape(names)}</p>" if names else ""}
</section>
<section>
<h2>What it is about</h2>
<form method="post" action="/please-check/{finding["finding_id"]}"><fieldset><legend>Tick all that fit</legend>
{ticks}</fieldset>
<button>Save and go on</button></form>
<details><summary>What each kind means</summary>
{meaning}</details>
</section></div>
"""


def look_again(application_id, client, sentence, later, open_ones, message, now):
    """An application where nothing happened for a while. open_ones: its open questions."""
    links = "".join(f'<p><a href="/please-check/{one["finding_id"]}">{escape(one["what"])}</a></p>\n' for one in open_ones)
    return facts([("Application", f'<a href="/applications/{application_id}">{application_id}</a>'), ("Client", escape(client["client_name"]))]) + f"""{message}<p>{escape(sentence)}</p>
{"<h2>Open questions</h2>" + links if links else ""}<h2>Write to the client</h2>
{messagepage.notice(now)}<form method="post" action="/look-again/{application_id}">{messagepage.field(now, "", 8)}
<div class="row"><button name="send" value="yes">Send this message</button><button name="send" value="no" class="quiet">{escape(later)}</button></div></form>
"""


def _found_by_a_rule(finding, draft, change, mistakes, locked, call, reason, now, section, warning, reason_has_passed):
    """The paper itself, a prepared question and the choices, where there are any. mistakes: only when the tool closed the application alone."""
    address, parts = f"/please-check/{finding['finding_id']}", []
    if finding["paper_id"]:
        parts.append(f'<p><a href="{address}/paper" target="_blank">Open the paper</a></p>')
    if draft or finding["finding_kind"] == checking.QUESTION:
        message = _message(address, draft, now, finding["finding_kind"] == checking.QUESTION, warning)
        parts.append(f'<div class="two"><section>\n{message}</section>\n{_section(*section)}</div>' if section else message)
    elif finding["draft_state"]:
        parts.append(f"<p>{'The message to the client was sent' if finding['draft_state'] == 'Sent' else 'A person decided not to send the message'} on {day(finding['draft_on'])}.</p>")
    if change:
        name = escape(finding["form_field"] + (f" of {change.whose}" if change.whose else ""))
        parts.append(f"<h2>{name}</h2>\n" + facts([("Today", escape(change.shown or "Empty")), ("In the email", escape(finding["by_model"]))]))
    if change and change.in_the_crm:
        parts.append(WAITS_IN_THE_CRM)
    elif change:
        parts.append(f'''<form method="post" action="{address}"><input type="hidden" name="before" value="{escape(str(change.before or ""))}"><p><label>New detail<input class="below" name="words" size="60" value="{escape(finding["by_model"])}" autocomplete="off"></label></p>
<div class="row"><button name="use" value="yes">{checking.USE_DETAIL}</button><button name="use" value="no" class="quiet">{checking.NOT_MEANT}</button></div></form>''')
    choices = [one for one in checking.choices(finding, bool(mistakes), reason_has_passed) if not locked or one == checking.TO_THE_AML_TEAM]
    if choices:
        asked = f'<p class="small"><label>If it looks fine: why?<input name="reason" value="{escape(reason)}" autocomplete="off"></label></p>\n' if any(one.with_reason for one in choices) else ""
        asked += select("mistake", "If the AI was wrong. What kind of mistake?", mistakes) if mistakes else ""
        buttons = "".join(f'<button name="choice" value="{one.key}"{" class=quiet" if place else ""}{" formnovalidate" if one == checking.TO_THE_AML_TEAM else ""}>{one.button}</button>' for place, one in enumerate(choices))
        parts.append(f'<form method="post" action="{address}">\n{asked}{call}<div class="row">{buttons}</div></form>')
    return "\n".join(parts) + "\n"


def _section(place, before, line, after):
    """One line can leave out the half that matters, so the person sees all of its section."""
    return f"""<section>
<h2>{escape(place)}</h2>
<div class="words">{escape(before)}<mark>{escape(line)}</mark>{escape(after)}</div></section>
"""


def _message(address, draft, now, is_answer, warning):
    """is_answer: the fixed answer can take the place of the draft. It cannot explain why a product is not possible, or ask which paper is right."""
    source = f"<p>From: {escape(draft.source)}</p>" if draft else "<p>The company documents that the tool may use do not answer this, so nothing is prepared. Please write the answer yourself.</p>"
    words = messagepage.field(now, draft.words if draft else "", len(draft.words.splitlines()) + 4 if draft else 14) if is_answer or not now.only else f'<div class="words">{escape(draft.words)}</div>'
    send = f'<button name="send" value="yes">{checking.SEND_IT}</button>' if (is_answer or not now.only) else ""
    return f"""<h2>Message to the client</h2>
{messagepage.notice(now)}{f"<p><strong>{escape(warning)}</strong></p>" if warning else ""}{source}
<form method="post" action="{address}">{words}
<div class="row">{send}<button name="send" value="no" class="quiet">{checking.DO_NOT_SEND}</button></div></form>"""


def _choices(finding, field, first, second):
    """What each tool read, and room for something else. Nothing is chosen beforehand, so that nobody clicks through."""
    listed, rows = list(field.choices), []
    for words in listed or list(dict.fromkeys(filter(None, (first, second)))):
        who = " and ".join(name for name, read in (("the AI model", first), ("the second tool", second)) if read == words)
        rows.append(_choice(words, escape(words), f"Read by {who}" if who else ""))
    if not listed:
        rows.append(_choice("other", "Something else", "Type it as it stands on the form") + f'<p class="other"><label>{escape(field.name)}<input name="other" autocomplete="off"></label></p>')
    rows.append(_choice("empty", "It is empty on the form", "Then the client is asked for it"))
    return f'<form method="post" action="/please-check/{finding["finding_id"]}"><fieldset><legend>What stands on the form?</legend>\n' + "\n".join(rows) + "</fieldset>\n<button>Use this answer</button></form>\n"


def _choice(value, words, note):
    return f'<label class="choice"><input type="radio" name="answer" value="{escape(value)}" required> <span>{words}{f"<small>{escape(note)}</small>" if note else ""}</span></label>'
