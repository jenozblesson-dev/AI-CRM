"""The 6 fixed messages: which one is due, the 6 send checks, and the practice outbox (section 7, step 6).

No real message is ever sent. The words come from texts.json, and rules fill in the gaps. The AI model writes no part of them.
"""
import threading
from dataclasses import dataclass, replace

from app import again, ai_record, checking, closing, dates, files, gate, letters, log, needs, rules, texts, writing
from app.pages import day

FIRST, STILL, REMINDER, LAST_REMINDER, CLOSED, WELCOME = "M1", "M2", "M3", "M4", "M5", "M6"
KINDS = {FIRST: "We have your application", STILL: "Still needed", REMINDER: "First reminder", LAST_REMINDER: "Second reminder", CLOSED: "We closed your application", WELCOME: "Welcome"}
OWN = "Written by a person"
WAITS, SENT, NOT_SENT = "Waits for a person", "Sent", "Not sent"
EMAIL, LETTER, LARGE = "Email", "Letter", "Letter in large print"
TOOL = log.TOOL
RULES_OF = {REMINDER: ["first_reminder"], LAST_REMINDER: ["second_reminder"], CLOSED: ["close_after"], WELCOME: ["company_opening"]}  # and the list of what we need
HOME_ADDRESS = "My home address"  # what the form says when letters go to the usual address
POWER_OF_ATTORNEY = "Power of attorney"
STAGES = checking.GOES_ON, checking.WAITS, checking.WAITS_FOR_CLIENT  # only then the tool writes about papers
MISSING = (needs.NEEDED, needs.NOT_RIGHT)
_one_at_a_time = threading.Lock()  # the loop and a person never send the same message together


class NotWaiting(Exception):
    """Somebody else, or the tool itself, was faster."""


@dataclass(frozen=True)
class Message:
    kind: str
    words: str = ""
    how: str = EMAIL
    to: str = None
    waits_because: tuple = ()


def step(parts, application_id, record):
    """Sends what is due today, or prepares it for New Business. It is safe to call in every round."""
    with _one_at_a_time:
        application, rows, sent = _facts(parts, application_id)
        if application["stage"] not in STAGES:
            return  # what was prepared before the AML team got the case, or on the day of the opening, still waits for a click
        message, waiting = due(parts, application, record, rows, sent), waiting_of(parts, application_id)
        if message:
            message = write(parts, application, record, message.kind, rows)
            message = replace(message, waits_because=tuple(dict.fromkeys(problems(parts, application, record, message, rows, sent))))
            if not message.waits_because and _full_day(parts, sent):
                message = None
        if message and not message.waits_because:
            _save(parts, application, message, waiting, TOOL)
        else:
            _prepare(parts, application_id, message, waiting)


def _facts(parts, application_id):
    of_this = lambda part: [row for row in parts.database.rows(part) if row["application_id"] == application_id]  # noqa: E731
    return of_this("applications")[0], of_this("needed_papers"), [row for row in of_this("messages") if row["message_state"] == SENT]


def waiting_of(parts, application_id):
    return next((row for row in parts.database.rows("messages") if row["application_id"] == application_id and row["message_state"] == WAITS), None)


# Which message is due?

def due(parts, application, record, rows, sent):
    declined = _declined(parts, application["application_id"])
    if not any(row["kind"] == FIRST for row in sent) and FIRST not in declined:
        return Message(FIRST)
    if not missing_of(rows) or closing.a_file_waits(record):
        return None
    if _asks_again(parts, application, record, rows, sent):
        return Message(STILL)
    request, today = last_request(rows), parts.today()
    if not request or today >= closing.day_after(request) and declined & {STILL, CLOSED}:
        return None  # a person decided not to write. The application stays open until something comes
    try:
        kind, when = next_step(parts, application, rows, sent)
    except rules.NoRule:
        return None  # the day of the next message is not known yet. The page says so
    return Message(kind) if today >= when else None


def next_step(parts, application, rows, sent):
    """(which reminder or the closing, its day) after the last request. (None, None) when a person decided not to write any more."""
    request, declined = last_request(rows), _declined(parts, application["application_id"])
    if parts.today() >= closing.day_after(request) and declined & {STILL, CLOSED}:
        return None, None
    case = rules.Case(last_request=request)
    for kind, rule in ((REMINDER, "first_reminder"), (LAST_REMINDER, "second_reminder")):
        if not _sent_since(sent, kind, request) and kind not in declined:
            return kind, dates.add_working_days(request, case[rule])
    return CLOSED, closing.day_after(request)


def _declined(parts, application_id):
    """What a person did not send since the last request."""
    kinds = set()
    for row in parts.database.rows("messages"):
        if row["application_id"] == application_id:
            if row["message_state"] == SENT and row["kind"] in (FIRST, STILL):
                kinds = set()
            elif row["message_state"] == NOT_SENT:
                kinds.add(row["kind"])
    return kinds


def _asks_again(parts, application, record, rows, sent):
    """Something is new for the client. Or the day of the closing has come, but the client did not get both reminders, or one of the other closing
    checks was not true. Then the client is asked again and all days start again, also when the check is true later."""
    if _news(rows) or _papers_came(parts, application, record, sent):
        return True
    request = last_request(rows)
    if not request or parts.today() < closing.day_after(request) or _declined(parts, application["application_id"]) & {STILL, CLOSED}:
        return False
    waiting = waiting_of(parts, application["application_id"])
    asked = next((row for row in reversed(sent) if row["kind"] in (FIRST, STILL)), None)
    reminders = {kind for kind in (REMINDER, LAST_REMINDER) if _sent_since(sent, kind, request)}
    return bool(waiting and waiting["kind"] == STILL) or not closing.nothing_speaks_against(record, request, reminders, asked)


def _papers_came(parts, application, record, sent):
    """The client sent something since we asked, but it was not what we need. The answer says so, also when the list is still the same."""
    asked = next((row for row in reversed(sent) if row["kind"] in (FIRST, STILL)), None)
    papers = {row["reply_id"] for row in parts.database.rows("replies") if row["application_id"] == application["application_id"] and row["reply_kind"] == "Papers"}
    if not asked or not papers or STILL in _declined(parts, application["application_id"]):
        return False
    return any(one["contact_id"] in papers for one in closing.came_after(record, asked, asked["sent_on"]))


def missing_of(rows):
    return [row for row in rows if row["state"] in MISSING]


def _came_in(rows):
    """What we asked for, and what is right now. The client was not told yet."""
    return [row for row in rows if row["state"] == needs.GOOD and row["asked_on"] and not row["told_on"]]


def _news(rows):
    return any(not row["told_on"] for row in missing_of(rows)) or bool(_came_in(rows))


def last_request(rows):
    """The day of the last request decides about the reminders and the closing."""
    return dates.day_of(max((row["asked_on"] for row in missing_of(rows) if row["asked_on"]), default=None))


def _sent_since(sent, kind, request):
    return any(row["kind"] == kind and row["sent_on"] >= request.isoformat() for row in sent)


def _full_day(parts, sent):
    """One application gets only so many automatic messages in a day. The next one takes in all that happened until then.
    The welcome message does not count, because the account opens at once."""
    today = parts.today()
    return sum(row["sent_on"] == today.isoformat() and row["sent_by"] == TOOL and row["kind"] != WELCOME for row in sent) >= rules.value("messages_a_day", today)


# The words

def write(parts, application, record, kind, rows):
    """The message as it goes out today."""
    client, today, missing = record["client"], parts.today(), missing_of(rows)
    request = last_request(rows) or today
    closes = today if kind == CLOSED else closing.day_after(request)
    case = rules.Case(last_request=request, check=today, closing=closes, opening=today, today=today)
    came_again = _came_again(parts, application, record) if kind == STILL else []
    already = _already_there(parts, application, record, rows, came_again) if kind == STILL else []
    name = {FIRST: "M1_complete" if not missing else "M1_file_waits" if closing.a_file_waits(record) else "M1", STILL: f"M2{'_came_in' if _came_in(rows) else ''}{'_already' if already else ''}",
            WELCOME: "M6_charge" if client["client_type"] in ("Company", "Trust") else "M6"}.get(kind, kind)
    people = {who["person_id"]: who for who in record["people"]}
    gaps = dict(name=client["main_contact"], client=client["client_name"], product=client["product"], request_day=day(request.isoformat()), closing_day=day(closes.isoformat()),
                list=_as_list(item(row, people, client, case, today, came_again) for row in missing), already=_as_list(already), we_look_first=texts.write("we_look_first", today), came_in=_as_list(f"{row['type']} of {_whose(row, people, client)}" for row in _came_in(rows)))
    subject, body, ending = (texts.write(text, today, case, **gaps) for text in (f"{kind}_subject", name, "message_ending"))
    return _to_the_client(kind, f"{subject}\n\n{body}\n\n{ending}", record)


def _asks(message, today):
    """M1 asks for nothing while a file waits in the CRM, because that file can be what is missing. Then no days start, and M2 has the list later."""
    return message.kind == STILL or message.kind == FIRST and texts.write("we_look_first", today) not in message.words


def _since_we_asked(parts, application, record):
    """What the client wrote since then."""
    asked = next((row for row in reversed(_facts(parts, application["application_id"])[2]) if row["kind"] in (FIRST, STILL)), None)
    return closing.came_after(record, asked, asked["sent_on"]) if asked else []


def _came_again(parts, application, record):
    """The papers that the client sent once more."""
    numbers = {paper_id for paper_id, _ in again.papers(_since_we_asked(parts, application, record))}
    return [paper for paper in record["papers"] if paper["paper_id"] in numbers]


def _already_there(parts, application, record, rows, came_again):
    """One line for each file that no line of the list is about: a right one, one of another person, or one of another client. The last line is the same for each
    answer of New Business, because a difference would be a hint. While the question is open, no message goes out."""
    today, case, people = parts.today(), rules.Case(check=parts.today()), {who["person_id"]: who for who in record["people"]}
    listed = lambda paper: any(_is_about(row, paper, case) for row in missing_of(rows))  # noqa: E731
    lines = [texts.write("item_already", today, item=f"{paper['type']} of {_whose(paper, people, record['client'])}") for paper in came_again if not listed(paper)]
    return lines + [texts.write("item_not_usable", today, day=day(email["date"])) for email in again.of_another_client(_since_we_asked(parts, application, record))]


def _is_about(row, paper, case):
    """Whether this line of the list says something about a paper that came again."""
    return row["asked_by"] == needs.AML_TEAM and needs.is_of(row["type"], row["person_id"], paper, case) or row["state"] == needs.NOT_RIGHT and row["paper_id"] == paper["paper_id"]


def _to_the_client(kind, words, record):
    """By email or as a letter, as the CRM says."""
    client, contact = record["client"], main_contact(record)
    if _large_print(record) or not client["email"] or client["prefers"] == "Letter":
        return Message(kind, words, LARGE if _large_print(record) else LETTER, contact["address"] if contact else None)
    return Message(kind, words, EMAIL, client["email"])


def list_of(record, rows, today):
    """What we still need, one line for each thing."""
    people = {who["person_id"]: who for who in record["people"]}
    return _as_list(item(row, people, record["client"], rules.Case(check=today, today=today), today) for row in missing_of(rows))


def _as_list(lines):
    return "\n".join(f"- {line}" for line in lines)


def _whose(row, people, client):
    return people[row["person_id"]]["full_name"] if row["person_id"] in people else client["client_name"]


def item(row, people, client, case, today, came_again=()):
    """One line of the list, with what counts and with what is wrong. came_again: the papers that the client sent once more."""
    who = _whose(row, people, client)
    if row["type"] == needs.FORM:
        line = texts.write("item_form", today)
    elif row["type"] == needs.PHOTO:
        child = row["person_id"] in people and people[row["person_id"]]["role"] == "Beneficiary"
        line = texts.write("item_photo_id_child" if child else "item_photo_id", today, who=who)
    elif row["type"] == needs.SOURCE_PAPER:
        line = texts.write("item_source_of_wealth", today, who=who)
    elif row["type"] == needs.ADDRESS:
        line = texts.write("item_proof_of_address", today, case, who=who)
    else:
        line = texts.write("item_paper" if row["type"] in _papers_of(case) else "item_detail", today, what=row["type"], who=who)
    if any(_is_about(row, paper, case) for paper in came_again):
        return texts.write("item_have_it", today, item=line) if row["asked_by"] == needs.AML_TEAM else texts.write("item_same_file", today, item=line, wrong=row["wrong"])
    return texts.write("item_not_right", today, item=line, wrong=row["wrong"]) if row["state"] == needs.NOT_RIGHT and row["wrong"] else line


def _papers_of(case):
    return case["company_papers"] + case["trust_papers"]


def main_contact(record):
    client = record["client"]
    if client["client_type"] == "Individual":
        return record["people"][0] if record["people"] else None
    return next((who for who in record["people"] if checking.form.same_words(who["full_name"], client["main_contact"] or "")), None)


# The 6 send checks

def problems(parts, application, record, message, rows, sent):
    """Why this message cannot go out alone. Nothing here means that all 6 checks are true."""
    today = parts.today()

    def because(name, **gaps):
        return texts.write(name, today, **gaps)

    # 1. It is one of the 6 messages, in the words of texts.json
    if message.kind not in KINDS or message.words != write(parts, application, record, message.kind, rows).words:
        yield because("waits_not_fixed")
    # 2. Nothing in this application waits for a person
    if any(row["application_id"] == application["application_id"] and row["finding_kind"] != checking.OPENING for row in checking.open_ones(parts)):
        yield because("waits_for_person")
    # 3. The name and the address are confirmed in the CRM, and belong to the main contact
    if not record["confirmed"] or not message.to or not main_contact(record):
        yield because("waits_no_address")
    details = next((row for row in parts.database.rows("form_details") if row["application_id"] == application["application_id"]), None)
    other = details and details["letters_to"]
    if message.how != EMAIL and other and other != HOME_ADDRESS and not checking.form.same_words(other, message.to or ""):
        yield because("waits_other_address", address=other)
    # 4. Each thing in the message is on the list of the rules, and is called by its name there
    for row in missing_of(rows):
        if not needs.is_known(row["type"], today):
            yield because("waits_unknown_paper", what=row["type"])
    # 5. The CRM shows nothing that this message would ignore. New Business may not see what it is, so the reason does not say it
    if closing.crm_shows_something(record) or any(one["kind"] == POWER_OF_ATTORNEY and not one["checked_on"] for one in record.get("permissions", ())):
        yield because("waits_crm")
    # 6. It was not sent before for the same request
    if _was_sent(parts, application, record, message.kind, rows, sent):
        yield because("waits_sent_before")
    # And the one place that is asked first
    if not gate.may_work_alone(parts, gate.MESSAGES):
        yield because("waits_switch")


def _large_print(record):
    return any(closing.LARGE_PRINT in note["support"].lower() for note in record.get("support_notes", ()))


def _was_sent(parts, application, record, kind, rows, sent):
    if kind == STILL:
        return not _asks_again(parts, application, record, rows, sent)
    request = last_request(rows) if kind in (REMINDER, LAST_REMINDER, CLOSED) else None
    return _sent_since(sent, kind, request) if request else any(row["kind"] == kind for row in sent)


# The outbox

def _prepare(parts, application_id, message, waiting):
    """At most one waits for each application. It is written again when something changed, and it goes when it is not due any more."""
    if waiting and message and all(waiting[key] == value for key, value in _as_row(message).items()):
        return
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        _prepare_inside(parts, db, application_id, message, waiting)


def _prepare_inside(parts, db, application_id, message, waiting):
    number = waiting["message_id"] if waiting else _next(db)
    db.execute("DELETE FROM messages WHERE message_id = ? AND message_state = ?", [number, WAITS])
    if message:
        parts.database.add_inside(db, "messages", application_id=application_id, message_id=number, message_state=WAITS, **_as_row(message))
        log.add(parts, db, f"Prepared {message.kind}: {KINDS[message.kind]}", TOOL, application_id, number)


def _as_row(message):
    return dict(kind=message.kind, sent_how=message.how, sent_to=message.to, words=message.words, waits_because="\n".join(message.waits_because))


def welcome(parts, application, record):
    """The message for the day of the opening. If it cannot go out alone, the account opens all the same."""
    _, rows, sent = _facts(parts, application["application_id"])
    message = write(parts, application, record, WELCOME, rows)
    return replace(message, waits_because=tuple(dict.fromkeys(problems(parts, application, record, message, rows, sent))))


def send_or_prepare(parts, db, application, message):
    """db: the open change in which the account is opened. A message that still waited is not needed any more."""
    row = db.execute("SELECT * FROM messages WHERE application_id = ? AND message_state = ?", [application["application_id"], WAITS]).fetchone()
    if message.waits_because:
        _prepare_inside(parts, db, application["application_id"], message, row)
    else:
        _save_inside(parts, db, application, message, row, TOOL)


def prepare_the_last_message(parts, db, application, record):
    """New Business closed the application, because the client did not answer. The message about it waits for a click."""
    message = write(parts, application, record, CLOSED, ())
    _prepare_inside(parts, db, application["application_id"], replace(message, waits_because=(texts.write("closed_by_a_person", parts.today()),)), None)


def opening_charge(client, today):
    return rules.Case(opening=today)["company_opening"] if client["client_type"] in ("Company", "Trust") else 0


def _next(db):
    return f"M{1 + int(db.execute('SELECT COALESCE(MAX(CAST(SUBSTR(message_id, 2) AS INTEGER)), 0) FROM messages').fetchone()[0]):04d}"


def _save(parts, application, message, waiting, who, opened=None):
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        _save_inside(parts, db, application, message, waiting, who, opened)


def _save_inside(parts, db, application, message, waiting, who, opened=None):
    """The message, its entry in the CRM, the new dates of the list and the line about the work belong together. The entry in the CRM has the number of
    the message, so a second try after a stop writes the same entry again and never a second one."""
    today = parts.today().isoformat()
    number = waiting["message_id"] if waiting else _next(db)
    if waiting and not db.execute("DELETE FROM messages WHERE message_id = ? AND message_state = ?", [number, WAITS]).rowcount:
        raise NotWaiting(number)
    parts.database.add_inside(db, "messages", application_id=application["application_id"], message_id=number, kind=message.kind, sent_on=today, sent_how=message.how, sent_to=message.to,
                              words=message.words, sent_by=who, message_state=SENT)
    log.add(parts, db, f"Sent {message.kind}: {KINDS[message.kind]}", who, application, number, RULES_OF.get(message.kind, ("photo_id", "proof_of_address")))
    if _asks(message, parts.today()):
        db.execute(f"UPDATE needed_papers SET asked_on = ? WHERE application_id = ? AND state IN ({', '.join('?' * len(MISSING))})", [today, application["application_id"], *MISSING])
        db.execute("UPDATE needed_papers SET told_on = ? WHERE application_id = ?", [today, application["application_id"]])
    if who == TOOL:
        ai_record.done_alone(parts, db, gate.MESSAGES, f"Sent {message.kind}: {KINDS[message.kind]}", application["client_id"], "The list of what we need", "All 6 send checks", ai_record.RULE)
    else:
        _decided(parts, db, application, message.kind, ai_record.TAKEN, who, opened)
    if message.kind == CLOSED and application["stage"] != closing.CLOSED:
        if who == TOOL:
            ai_record.done_alone(parts, db, gate.MESSAGES, f"{ai_record.CLOSED}: {closing.NO_REPLY}", application["client_id"], "The dates of the last request and the reminders", "All 5 closing checks", ai_record.RULE)
        closing.close(parts, db, application, closing.NO_REPLY, who)
    _put_out(parts, application, number, message, who)


def send_own(parts, db, application, record, words, who):
    """What a person wrote or checked."""
    message, number = _to_the_client(OWN, words, record), _next(db)
    if not message.to:
        raise checking.NotPossible("The CRM has no email and no address of the main contact. Please add it there first.")
    parts.database.add_inside(db, "messages", application_id=application["application_id"], message_id=number, kind=OWN, sent_on=parts.today().isoformat(), sent_how=message.how, sent_to=message.to, words=words, sent_by=who, message_state=SENT)
    log.add(parts, db, "Wrote to the client", who, application, number)
    _put_out(parts, application, number, message, who)


def write_own(parts, application, account, words):
    """New Business writes to the client without a question or a prepared message, for example in place of a fixed message that they did not send."""
    words = words.replace("\r\n", "\n").strip()
    if not words:
        raise checking.NotPossible("Please write the message first.")
    writing.check(parts, application, account, words)
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        send_own(parts, db, application, parts.crm.client(application["client_id"]), words, account["person"])


def _put_out(parts, application, number, message, who):
    """The entry in the CRM has the same words for every message, also for the closing and the welcome. So nobody can see which one named a paper for the AML team."""
    today = parts.today().isoformat()
    if message.how != EMAIL:
        files.make_folder(parts.outbox, files.LETTER)
        files.save(file_of(parts, number), letters.pdf(message.to, today, message.words, message.how == LARGE), files.LETTER)
    parts.crm.add_contact(application["client_id"], dict(contact_id=number, client_id=application["client_id"], date=today, how="Email" if message.how == EMAIL else "Letter", direction="To client",
                                                         what_was_said=texts.write("for_the_crm", parts.today()), reason="Message from us", written_by=who))


def file_of(parts, number):
    return parts.outbox / f"{number}.pdf"


def _decided(parts, db, application, kind, decision, who, opened):
    """The line names the message. Its words stay in the outbox."""
    ai_record.suggested(parts, db, gate.MESSAGES, ai_record.RULE, application=application, about=f"Message {kind}", detail=KINDS[kind], words=f"{kind}. {KINDS[kind]}", group="O",
                        source="The list of what we need", decision=decision, changed_to=None, who=who, opened=opened)


def decide(parts, number, account, send, opened):
    """New Business sends a prepared message as it is, or does not send it."""
    with _one_at_a_time:
        waiting = next((row for row in parts.database.rows("messages") if row["message_id"] == number and row["message_state"] == WAITS), None)
        if not waiting:
            raise NotWaiting(number)
        application, rows, sent = _facts(parts, waiting["application_id"])
        if not send:
            return _do_not_send(parts, application, waiting, account["person"], opened)
        writing.check(parts, application, account)
        if not can_be_sent(parts, waiting):  # the page has no button then, but it can have been open before
            raise checking.NotPossible(texts.write("waits_for_person", parts.today()))
        if waiting["kind"] == CLOSED and application["stage"] != closing.CLOSED and due(parts, application, parts.crm.client(application["client_id"]), rows, sent) != Message(CLOSED):
            raise NotWaiting(number)  # something came from the client in the meantime
        if not waiting["sent_to"]:
            raise checking.NotPossible("The CRM has no email and no address of the main contact. Please add it there first.")
        _save(parts, application, Message(waiting["kind"], waiting["words"], waiting["sent_how"], waiting["sent_to"]), waiting, account["person"], opened)


def _do_not_send(parts, application, waiting, who, opened):
    """The same message is not prepared again for the same request."""
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("UPDATE messages SET message_state = ?, waits_because = NULL WHERE message_id = ? AND message_state = ?", [NOT_SENT, waiting["message_id"], WAITS]).rowcount:
            raise NotWaiting(waiting["message_id"])
        if waiting["kind"] in (FIRST, STILL):
            db.execute("UPDATE needed_papers SET told_on = ? WHERE application_id = ?", [parts.today().isoformat(), application["application_id"]])
        log.add(parts, db, f"Decided not to send {waiting['kind']}: {KINDS[waiting['kind']]}", who, application, waiting["message_id"])
        _decided(parts, db, application, waiting["kind"], ai_record.NOT_USED, who, opened)


def for_a_click(parts):
    """What only a person can send. A message that waits for another open question goes out after that decision."""
    return [row for row in parts.database.rows("messages") if row["message_state"] == WAITS and can_be_sent(parts, row)]


def can_be_sent(parts, waiting):
    """What waits only because of another open question goes out by itself after that decision."""
    return texts.write("waits_for_person", parts.today()) not in waiting["waits_because"].split("\n")
