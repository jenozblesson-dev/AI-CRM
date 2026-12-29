"""Things that a person must look at before the tool goes on, and what happens with the answer.

Each one is a row in "findings". A value of the form that two tools read differently is used only after a person has chosen it.
"""
from dataclasses import dataclass

from app import ai_record, aml, closing, crm, files, form, gate, log, reading, reserve, undo

VALUE, ORDER, NOT_OURS, CONTACT = "Value on the form", "Order to the AI", "Not our form", "Main contact"
PRODUCT, OWNERS, PAPER, DIFFERS, CALL = "Product rule", "Who owns the money", "Unusual paper", "Two papers differ", "Call the client"
ORIGINALS, HANDLED = "Original papers", "This is done"
OPENING, SET_BACK, OPENED, MAY_OPEN = "Opening check", "Account set back", "The account was opened", "The account can open now"
REPLY, OPENED_AGAIN, STAYS_CLOSED = "Reply after closing", "The application was opened again", "It stays closed"
FOR_THE_HEAD, ONLY_THE_HEAD = (REPLY, SET_BACK), "Only the Head of New Business can open it again."
QUESTION, CHANGE, STOP = "Question of the client", "Change by the client", "The client wants to stop"
WILL_NOT_SAY, SIGN, UNCLEAR = "Will not say where the money comes from", "Complaint, support or danger", "Reply is not clear"
NOT_MEANT, STOPPED, GO_ON, DEALT_WITH = "This is not what the client meant", "The client stopped", "The application goes on", "A person dealt with it"
TO_SORT, CHOSEN = "Reply to read", "Chosen: "  # the second one begins the decision, before the kinds that a person ticked
WITH_AML, READY = "Being checked", "Ready to open"  # the first one: the AML team has the case. No page says so
TO_AML, DOES_NOT_GO_ON = "aml", "The application does not go ahead"  # the first one is saved only in the reserved part of the record
USE_FORM, NEW_FORM = "The form can be used", "The client is asked for a new form"
READ_IT, ASK_FOR_FORM = "The form is fine, read it", "Ask the client for a new form"  # words on buttons
SEND_IT, DO_NOT_SEND, USE_DETAIL, OPEN_IT, USE_ANSWER = "Send this message", "Do not send it", "Use this detail", "Open this account", "Use this answer"
CONFIRMED = "Confirmed in the CRM"
SENT = "Sent"  # the message about a question went out
GONE = "This is no longer so"
OWNERS_RIGHT, OWNERS_CHANGED = "The owners on the form are right", "The owners in the CRM were changed"
LOOKS_FINE, NEW_COPY = "Looks fine", "The client is asked for another copy"
MAY_ALLOW = ":may"  # ends the code of a question about a product that a person may allow
MAY_HOLD, NO_QUESTION, CALLED, NO_ANSWER = "The client may hold the product", "No question is needed", "The client was called", "The client did not answer"
SEEN = "The AML team has it"  # never saved
ASKS_AGAIN = {GONE, OWNERS_CHANGED}  # after these, the same thing is asked about again when it is still or again so
WAITS, WAITS_FOR_CLIENT, GOES_ON = "Needs New Business", "Waiting for the client", "New"
PRIVATE_WORDS = "National Insurance number"  # what a list says in place of the number
NOTHING = "Nothing found"


@dataclass(frozen=True)
class ToLook:
    """Something that a fixed rule found. The code names the rule, so that the same thing is not asked twice."""
    code: str
    kind: str
    words: str
    about: str
    paper_id: str = None


@dataclass(frozen=True)
class Call:
    """What the Head of New Business says about the call to the AML team: two names from lists, a day and a time. No words of their own."""
    phoned_by: str = ""
    spoke_to: str = ""
    day: str = ""
    time: str = ""


class AlreadyDone(Exception):
    """Another person was first."""


class NotPossible(Exception):
    """The answer does not fit. The text says what to do."""


def add(parts, db, application_id, kind, what, about="Application form", picture=None, **more):
    """A new thing to look at. The application waits from now on."""
    number = db.execute("SELECT COUNT(*) FROM findings").fetchone()[0] + 1
    finding_id = f"F{number:04d}"
    parts.database.add_inside(db, "findings", application_id=application_id, finding_id=finding_id, finding_kind=kind, what=what, about=about, **more)
    if picture:
        files.make_folder(parts.pictures, files.PICTURE)
        files.save(picture_of(parts, {"finding_id": finding_id}), picture, files.PICTURE)
    finding = dict(application_id=application_id, finding_id=finding_id, finding_kind=kind, sentences=more.get("sentences"))
    if may_be_passed(finding) or _only_new_business_may_see(db, application_id):
        reserve.about(parts, db, reserve.CAME_UP, log.TOOL, finding)
    else:
        log.add(parts, db, "Asked New Business to look at something", log.TOOL, application_id, _which(db, finding))
    set_stage(parts, db, application_id)


def _only_new_business_may_see(db, application_id):
    """While the AML team has the case, and after its approval."""
    return db.execute("SELECT 1 FROM applications WHERE application_id = ? AND stage = ? UNION SELECT 1 FROM aml_answers WHERE application_id = ? AND aml_answer = ?",
                      [application_id, WITH_AML, application_id, aml.APPROVED]).fetchone() is not None


def had_it(db, application_id):
    """From the first time that the case was passed on until the account is open or the application is closed. Every application has a first pass, so this is no hint."""
    return db.execute("SELECT 1 FROM applications JOIN hand_overs USING (application_id) WHERE application_id = ? AND stage IN (?, ?, ?, ?, ?)",
                      [application_id, GOES_ON, WAITS, WAITS_FOR_CLIENT, WITH_AML, READY]).fetchone() is not None


def is_approved(db, application_id):
    """The last answer of the AML team was "Approved", and the case was not passed on again since then."""
    [stage] = db.execute("SELECT stage FROM applications WHERE application_id = ?", [application_id]).fetchone()
    last = db.execute("SELECT aml_answer FROM aml_answers WHERE application_id = ? ORDER BY row DESC LIMIT 1", [application_id]).fetchone()
    return stage != WITH_AML and last is not None and last[0] == aml.APPROVED


def _which(db, finding):
    """Counts only what the ordinary record may show, so that no missing number says that there was another question."""
    rows = db.execute("SELECT finding_id FROM findings WHERE application_id = ? AND finding_id NOT IN (SELECT question FROM reserved) ORDER BY row", [finding["application_id"]])
    return f"Question {[row[0] for row in rows].index(finding['finding_id']) + 1} of this application"


def set_stage(parts, db, application_id):
    """Only between these three stages. A case that is further on stays where it is."""
    if db.execute("SELECT 1 FROM findings WHERE application_id = ? AND decided_on IS NULL", [application_id]).fetchone():
        stage = WAITS
    elif db.execute("SELECT 1 FROM needed_papers WHERE application_id = ? AND state IN ('Needed', 'Not right')", [application_id]).fetchone():
        stage = WAITS_FOR_CLIENT
    else:
        stage = GOES_ON
    db.execute("UPDATE applications SET stage = ? WHERE application_id = ? AND stage IN (?, ?, ?)", [stage, application_id, WAITS, WAITS_FOR_CLIENT, GOES_ON])


def open_ones(parts):
    return [row for row in parts.database.rows("findings") if not row["decided_on"]]


def lost(parts):
    """{application number: client number} of the clients that the CRM does not know any more, for example after an older copy of its data was put back. The lists leave them out, and name them for New Business."""
    found = {}
    for row in parts.database.rows("applications"):
        try:
            parts.crm.client(row["client_id"])
        except crm.UnknownClient:
            found[row["application_id"]] = row["client_id"]
    return found


def one(parts, finding_id):
    return next((row for row in parts.database.rows("findings") if row["finding_id"] == finding_id), None)


def close(parts, db, finding, who, decision, button="", passed_by=None, words="Answered a question"):
    """who: "Nobody" when it closes by itself. button: the words on the button that a person used. passed_by: who passed it to the AML team. That name is kept only in the reserved part.
    words: the step in the ordinary record."""
    done = db.execute("UPDATE findings SET decided_by = ?, decided_on = ?, decision = ? WHERE finding_id = ? AND decided_on IS NULL",
                      [who, parts.today().isoformat(), decision, finding["finding_id"]])
    if not done.rowcount:
        raise AlreadyDone
    answered(parts, db, finding, passed_by or who, button, words)
    set_stage(parts, db, finding["application_id"])


def answered(parts, db, finding, who, button="", words="Answered a question"):
    """The entry goes to the part of the record where the question came up. words: for the ordinary one."""
    itself = who == "Nobody"
    if reserve.holds(db, finding["finding_id"]):
        reserve.about(parts, db, reserve.CLOSED_ITSELF if itself else reserve.ANSWERED, log.TOOL if itself else who, finding, button)
    else:
        log.add(parts, db, "A question closed by itself" if itself else words, log.TOOL if itself else who, finding["application_id"], _which(db, finding))


def _the_same(db, finding):
    """This question and each time that it was asked again."""
    same = "application_id", "finding_kind", "finding_code", "paper_id", "what"
    return db.execute(f"SELECT finding_id, decided_on FROM findings WHERE {' AND '.join(f'{name} IS ?' for name in same)}", [finding[name] for name in same]).fetchall()


def was_passed(db, finding):
    """Whether somebody passed this question to the AML team before."""
    return any(reserve.was_answered(db, row["finding_id"], TO_THE_AML_TEAM.button) for row in _the_same(db, finding))


def ask_again(parts, db, finding):
    """The same question once more, as a new one. Nothing happens when it is open already."""
    if all(row["decided_on"] for row in _the_same(db, finding)):
        add(parts, db, finding["application_id"], finding["finding_kind"], finding["what"], about=finding["about"], **{name: finding[name] for name in ("finding_code", "paper_id", "sentences")})


def _stays_open(db, finding):
    """From the first time that the AML team gets the case, only a person closes such a question, also when the client sent another paper.
    It is so for each of them. If only those stayed open that somebody passed on, that would be a hint."""
    return may_be_passed(finding) and had_it(db, finding["application_id"])


def sync(parts, application_id, rule, current):
    """Opens what a rule finds now, and closes what is no longer so. rule: how the codes of this rule begin.

    What a person has decided is not asked again, as long as the words stay the same.
    """
    rows = [row for row in parts.database.rows("findings") if row["application_id"] == application_id and (row["finding_code"] or "").startswith(rule)]
    still = {(one.code, one.words) for one in current}
    old = [row for row in rows if not row["decided_on"] and (row["finding_code"], row["what"]) not in still]
    known = {(row["finding_code"], row["what"]): row["decision"] for row in rows}
    if rule == "paper:":  # what the AML team already had is not asked again
        passed = max((row["handed_on"] for row in parts.database.rows("hand_overs") if row["application_id"] == application_id), default="")
        known |= {(row["finding_code"], row["what"]): SEEN for row in rows if row["decision"] == GONE and row["decided_on"] <= passed}
    new = [one for one in current if known.get((one.code, one.words), GONE) in ASKS_AGAIN]
    if not old and not new:
        return
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in old:
            if not _stays_open(db, row):
                close(parts, db, row, "Nobody", GONE)
        for one in new:
            add(parts, db, application_id, one.kind, one.words, about=one.about, finding_code=one.code, paper_id=one.paper_id)


# A part of the form that two tools read differently

def readings(parts, finding):
    """What the AI model and the second tool read. A National Insurance number stands only beside the number itself."""
    if finding["form_field"] not in reading.PRIVATE:
        return finding["by_model"], finding["by_second"]
    row = next(row for row in parts.database.rows("form_details") if row["application_id"] == finding["application_id"])
    return row["ni_by_model"], row["ni_by_second"]


def value_of(parts, key, words):
    """What a person typed or chose for a part of the form, as our own value. None when they left it empty."""
    value, name = reading.as_value(key, words), parts.database.fields.parts["form_details"].fields[key].name
    if not words.strip() or value is not None:
        return value
    name = name if key in reading.PRIVATE else name[0].lower() + name[1:]
    if only := reading.words_for(key):
        raise NotPossible(f"Please choose one of these for the {name}: {', '.join(only)}.")
    raise NotPossible(f"This does not look like the {name}. Please type it as it stands on the form.")


def line_about_value(parts, db, application, key, by_model, value, who, **when):
    """What the AI model read, and what the person used. A National Insurance number is not named. when: as in ai_record.suggested."""
    field, private = parts.database.fields.parts["form_details"].fields[key], key in reading.PRIVATE
    if value is None:
        decision = ai_record.NOT_USED if by_model else ai_record.TAKEN
    else:
        decision = ai_record.TAKEN if by_model and value == reading.as_value(key, by_model) else ai_record.CHANGED
    used, suggested = (None if one is None else PRIVATE_WORDS if private else one for one in (reading.shown(key, value), by_model))
    ai_record.suggested(parts, db, gate.READING, ai_record.MODEL, application=application, about="Application form", detail=field.name, words=suggested or NOTHING,
                        group=field.group, source="The application form", decision=decision, changed_to=used if decision == ai_record.CHANGED else None, who=who, **when)


def decide_value(parts, application, finding, account, words, opened):
    """words: what the person chose or typed. Empty words mean that the part is empty on the form, so the client is asked for it."""
    key, by_model = finding["form_field"], readings(parts, finding)[0]
    value = value_of(parts, key, words)
    used = None if value is None else PRIVATE_WORDS if key in reading.PRIVATE else reading.shown(key, value)
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        close(parts, db, finding, account["person"], f"Used: {used}" if used else "Empty on the form", USE_ANSWER)
        both = ", ni_by_model = NULL, ni_by_second = NULL" if key in reading.PRIVATE else ""
        db.execute(f'UPDATE form_details SET "{key}" = ?{both} WHERE application_id = ?', [value, finding["application_id"]])
        line_about_value(parts, db, application, key, by_model, value, account["person"], opened=opened)
    files.delete(picture_of(parts, finding), files.PICTURE)


def picture_of(parts, finding):
    return parts.pictures / f"{finding['finding_id']}.png"


# The form as a whole

def decide_form(parts, finding, account, use, call=None):
    """For a form with an order to the AI, or a file that is not our form. No line in the suggestions, because the tool suggested nothing."""
    if use and finding["finding_kind"] != ORDER:
        raise NotPossible("This file is not our application form, so it cannot be used as one.")
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        _after_the_call(parts, db, finding, account, call)
        close(parts, db, finding, account["person"], USE_FORM if use else NEW_FORM, READ_IT if use else ASK_FOR_FORM)


# What a fixed rule found: products, owners and papers

@dataclass(frozen=True)
class Choice:
    key: str
    button: str
    decision: str
    line: str = None  # taken or not used, for the record of suggestions
    with_reason: bool = False


SUGGESTED = {OWNERS: "The owners or the papers must be changed", PAPER: "Ask the client for another copy", DIFFERS: "Ask the client which one is right", STOP: "Close the application"}
JOBS = {STOP: (gate.READING, ai_record.MODEL, "O", "The client's email")}
UNUSUAL_JOB = gate.UNUSUAL, ai_record.RULE, "N", "A fixed rule"
TO_THE_AML_TEAM = Choice(TO_AML, "Pass to the AML team", None)
ONLY_THE_HEAD_NOW = "Only the Head of New Business can close this question now."  # for each question that could be passed on, from the first time that the checks started


def may_be_passed(finding):
    """An unusual paper, an order to the AI in a form or in an email, or a client who will not say where the money comes from."""
    return finding["finding_kind"] in (PAPER, ORDER, WILL_NOT_SAY) or finding["finding_kind"] == UNCLEAR and bool(finding["sentences"])


def choices(finding, tool_closed_it=False, reason_has_passed=False):
    """What a person can choose. A product that the client cannot have is explained by a person, and there is nothing to choose, unless the reason has passed since then."""
    kind = finding["finding_kind"]
    if kind == PRODUCT:
        end = [Choice("end", "Close the application", DOES_NOT_GO_ON)] if finding["draft_state"] else []
        return ([Choice("may", "The client may hold it, go on", MAY_HOLD)] if finding["finding_code"].endswith(MAY_ALLOW) or reason_has_passed else []) + end
    if kind == CHANGE:  # a prepared detail has a form of its own
        return [] if finding["by_model"] else [Choice("done", "I put it right in the CRM, or nothing changes", DEALT_WITH)]
    if kind == OPENING:
        return [Choice("open", OPEN_IT, OPENED)] if finding["finding_code"] == "check:switch" else []
    return {OWNERS: [Choice("changed", "I changed the owners in the CRM", OWNERS_CHANGED, ai_record.TAKEN), Choice("right", "The owners on the form are right", OWNERS_RIGHT, ai_record.NOT_USED)],
            PAPER: [*([Choice("copy", "Ask the client for another copy", NEW_COPY, ai_record.TAKEN)] if finding["paper_id"] else []),  # a file of another client is not among our papers
                    Choice("fine", "Looks fine", LOOKS_FINE, ai_record.NOT_USED if finding["paper_id"] else None, with_reason=True), TO_THE_AML_TEAM],
            WILL_NOT_SAY: [TO_THE_AML_TEAM, Choice("go", "The client told us, go on", GO_ON)],
            SIGN: [Choice("go", "Go on", GO_ON)], UNCLEAR: [Choice("done", "I dealt with it, go on", DEALT_WITH), *([TO_THE_AML_TEAM] if may_be_passed(finding) else [])],
            STOP: [Choice("stop", "Close the application", STOPPED, ai_record.TAKEN), Choice("no", "This is not what the client meant", NOT_MEANT, ai_record.NOT_USED)],
            SET_BACK: [Choice("may", "The account can open now", MAY_OPEN)],
            ORIGINALS: [Choice("done", "This is done", HANDLED)],
            REPLY: [*([Choice("again", "Open it again, another reason", OPENED_AGAIN), Choice("wrong", "Open it again, the AI was wrong", OPENED_AGAIN)] if tool_closed_it else [Choice("again", "Open the application again", OPENED_AGAIN)]), Choice("stay", "Leave it closed", STAYS_CLOSED)],
            CALL: [Choice("called", "I called the client", CALLED)],
            DIFFERS: [Choice("none", "No question is needed", NO_QUESTION, ai_record.NOT_USED), *([Choice("end", "Close the application", NO_ANSWER)] if finding["draft_state"] else [])]}.get(kind, [])


def _after_the_call(parts, db, finding, account, call):
    """The call is saved together with the closing. The AML team can have got the case for the first time after the page was opened, so this looks once more."""
    if call:
        reserve.phoned(parts, db, account["person"], call, finding)
    elif may_be_passed(finding) and had_it(db, finding["application_id"]):
        raise NotPossible(ONLY_THE_HEAD_NOW)


def decide_found(parts, application, finding, account, key, reason, opened, mistake="", call=None, reason_has_passed=False):
    """call: a Call, when the case has been with the AML team. reason_has_passed: only time took the reason away, after it was explained to the client."""
    closed_line = closing.line_of(parts, application, finding)
    choice = next((one for one in choices(finding, bool(closed_line), reason_has_passed) if one.key == key), None)
    if not choice:
        raise NotPossible("Please choose one of the buttons.")
    if choice.with_reason and not reason.strip():
        raise NotPossible("Please write why the paper looks fine.")
    why = undo.AI_WRONG if key == "wrong" else undo.ANOTHER
    if choice.decision == OPENED_AGAIN and (missing := undo.what_is_missing(parts, closed_line, why, mistake)):
        raise NotPossible(missing)
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        _after_the_call(parts, db, finding, account, call)
        close(parts, db, finding, account["person"], choice.decision + (f": {reason.strip()}" if choice.with_reason else ""), choice.button)
        if choice.decision == OPENED_AGAIN:
            closing.open_again(parts, db, application, account["person"])
            undo.save(parts, db, closed_line, why, mistake, account["person"])
            parts.read_by_a_person(db, application)
        if choice.decision in (STOPPED, DOES_NOT_GO_ON):
            closing.close(parts, db, application, closing.STOPPED if choice.decision == STOPPED else closing.NOT_AHEAD, account["person"])
        if choice.decision == NO_ANSWER:
            closing.close(parts, db, application, closing.NO_REPLY, account["person"])
            parts.prepare_the_last_message(db, application)
        if choice.decision == CALLED:  # the call counts as the last request, so the days for the reminders start again
            today = parts.today().isoformat()
            db.execute("UPDATE needed_papers SET asked_on = ?, told_on = ? WHERE application_id = ? AND state IN ('Needed', 'Not right')", [today, today, finding["application_id"]])
        if choice.line and not finding["draft_state"]:
            job, made_by, group, source = JOBS.get(finding["finding_kind"], UNUSUAL_JOB)
            ai_record.suggested(parts, db, job, made_by, application=application, about=finding["about"], detail=finding["finding_kind"], words=SUGGESTED[finding["finding_kind"]],
                                group=group, source=source, decision=choice.line, changed_to=None, who=account["person"], opened=opened)


# The main contact stands in the CRM, so it is also put right there

def contact_problem(record):
    client, people = record["client"], record["people"]
    if client["client_type"] == "Individual":
        return None
    name = client["main_contact"]
    if not name:
        return "The form names no main contact, so we do not know whom to write to."
    if not any(form.same_words(name, who["full_name"]) for who in people):
        return f"{name} is named as the main contact, but is not one of the people on the form."
    return None


def check_contact(parts, application, record):
    """Opens a finding, and closes it again when the CRM has the right name."""
    problem = contact_problem(record)
    sync(parts, application["application_id"], "contact", [ToLook("contact", CONTACT, problem, "Main contact")] if problem else [])
