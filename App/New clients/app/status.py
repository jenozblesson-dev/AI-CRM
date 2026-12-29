"""Why an application is where it is, what happens next, and what needs a person.

Everything here comes from the facts that the rules found, and each sentence is a fixed one from texts.json. The AI model writes none of it.
"""
from dataclasses import dataclass, replace

from app import answers, checking, closing, crm, dates, gate, handover, messages, needs, opening, quiet, rules, second_checks, texts, working_out
from app.pages import day, weekday

STEPS = "Application", "Papers", "Checks", "Open"
DONE, NOW, LATER, STOPPED = "Done", "Now", "Later", "Closed"


def number_of(application):
    return application["application_id"]


def of(parts, part, application):
    return [row for row in parts.database.rows(part) if row["application_id"] == application["application_id"]]


# The sentence at the top

def sentence(parts, application, may):
    """One or two sentences for this person. Whoever may not see something reads the same words as for every other case."""
    stage, today = application["stage"], parts.today()
    client = parts.crm.client(application["client_id"])["client"]["client_name"]
    say = lambda name, **gaps: texts.write(f"status_{name}", today, client=client, **gaps)  # noqa: E731
    if not may.sees_stages:
        return say("open", day=day(application["opened_on"])) if stage == opening.OPEN else say("ended" if stage == closing.CLOSED else "in_progress")
    if stage == handover.WITH_AML:
        return handover.sentence(parts, application)
    file_waits = closing.a_file_waits(parts.crm.client(application["client_id"]))
    if stage == handover.READY:
        failed = [row["what"] for row in checking.open_ones(parts) if row["application_id"] == application["application_id"]] if may.checks else []
        waits = texts.write("account_not_made", today) if number_of(application) in parts.account_waits else ""
        return f"{say('approved')} {failed[0] if failed else say('file_waits') if file_waits else waits or say('last_checks')}"
    if stage == opening.OPEN:
        return say("open", day=day(application["opened_on"]))
    if stage == closing.CLOSED:
        until = closing.can_come_back_until(application)
        return f"{say('closed', day=day(application['closed_on']), because=application['closed_because'])} {say('can_come_back', until=day(until.isoformat())) if until else say('stays_closed')}"
    if form_waits(parts, application):
        return say("not_read_ai" if may.checks and parts.ai_stopped else "not_read")
    if stage == checking.WAITS:
        return _waits_for_new_business(parts, application, may, say)
    if stage == checking.WAITS_FOR_CLIENT:
        return f"{say('waits_for_client', what=what_we_wait_for(parts, application, may))} {_next_message(parts, application, may, say)}".strip()
    return say("file_waits" if file_waits else "new")


def _waits_for_new_business(parts, application, may, say):
    questions = [row for row in checking.open_ones(parts) if row["application_id"] == application["application_id"]]
    sent = [row["draft_on"] for row in questions if up_to_the_client(parts, application, row)]
    if questions and len(sent) == len(questions):  # the explanation or the question to the client went out
        return say("waits_for_answer", day=day(max(sent)))
    if not may.checks or not questions:
        return say("new_business_others")
    return say("new_business", what=lower_first(questions[0]["finding_kind"]))


SENT = messages.SENT


def up_to_the_client(parts, application, question):
    """The client has our message, so the next step is up to the client. When its reason has passed since then, a person decides."""
    return question["draft_state"] == SENT and not answers.reason_has_passed(parts, application, question)


def _next_message(parts, application, may, say):
    """The next message or the closing, from the same rules that send it."""
    rows, sent = of(parts, "needed_papers", application), [row for row in of(parts, "messages", application) if row["message_state"] == SENT]
    if messages.waiting_of(parts, application["application_id"]):
        return say("message_waits")
    if closing.a_file_waits(parts.crm.client(application["client_id"])):
        return say("file_waits")
    if not messages.last_request(rows):
        return say("first_message")
    try:
        step, when = messages.next_step(parts, application, rows, sent)
    except rules.NoRule as gap:  # the bank holidays of that year are not known yet, so no day is named
        return texts.no_rule(parts.today(), gap) if may.checks else ""
    if not step:
        return say("nothing_goes_out")
    if step == messages.CLOSED:
        return say("closes", day=weekday(when))
    return say("reminder" if gate.may_work_alone(parts, gate.MESSAGES) else "reminder_by_hand", day=weekday(when))


def what_we_wait_for(parts, application, may):
    """"photo ID and 4 other things"."""
    missing = messages.missing_of(of(parts, "needed_papers", application))
    if not missing:
        return in_number(len(missing), "thing")
    first = next((row for row in missing if row["type"] == needs.PHOTO), missing[0])
    others = len(missing) - 1
    return lower_first(first["type"].partition(":")[0]) + (f" and {in_number(others, 'other thing')}" if others else "")


def in_number(count, thing):
    return f"{count} {thing}{'' if count == 1 else 's'}"


def lower_first(words):
    """"Photo ID" becomes "photo ID". A name such as National Insurance stays as it is."""
    return words if words.startswith("National") else words[0].lower() + words[1:]


def form_waits(parts, application):
    """The newest form is there, but neither the tool nor a person has read it, and nobody was asked about it."""
    if application["stage"] not in (checking.GOES_ON, checking.WAITS, checking.WAITS_FOR_CLIENT):
        return False
    paper = working_out.latest_form(parts.crm.client(application["client_id"]))
    return bool(paper) and not any(row["paper_id"] == paper["paper_id"] and (part == "form_details" or row["finding_kind"] in (checking.ORDER, checking.NOT_OURS) and row["decision"] != checking.USE_FORM)
                                   for part in ("form_details", "findings") for row in of(parts, part, application))


# The path

def path(parts, application):
    """[(step, a word for where it stands)]"""
    stage = application["stage"]
    if stage == opening.OPEN:
        return [(step, DONE) for step in STEPS]
    if stage in (handover.WITH_AML, closing.CLOSED):
        now = STEPS.index("Checks")
    elif stage == handover.READY:
        now = STEPS.index("Open")
    else:
        now = STEPS.index("Papers" if of(parts, "needed_papers", application) else "Application")
    if stage == closing.CLOSED:
        return [("Application", DONE), (closing.CLOSED, NOW)]
    return [(step, DONE if place < now else NOW if place == now else LATER) for place, step in enumerate(STEPS)]


# Needs you

@dataclass(frozen=True)
class Need:
    application: dict  # its row, or None for a line about several
    words: str
    address: str  # empty when no page belongs to it
    more: int = 0  # how many other things of the same application wait


def needs_you(parts, may):
    """The list for New Business, in the order of section 9. Each application stands there once, at its most urgent place."""
    if not may.checks:
        return []
    today, lost = parts.today(), checking.lost(parts)
    rows = [row for row in parts.database.rows("applications") if row["application_id"] not in lost]
    questions, quiet_ones = {}, {row["application_id"] for row, _ in quiet.waiting(parts)}
    for one in checking.open_ones(parts):
        questions.setdefault(one["application_id"], []).append(one)
    late, asked, to_check, failed, in_the_crm, long_ago = [], [], [], [], [], []
    file_waits = texts.write("file_waits_too_long", today, rules.Case(today=today))
    waits = {row["application_id"] for row in rows if row["stage"] not in (opening.OPEN, closing.CLOSED) and closing.file_waits_too_long(parts.crm.client(row["client_id"]), today)}
    for row in rows:
        number = row["application_id"]
        mine = [one for one in questions.get(number, ()) if may.leads or one["finding_kind"] not in checking.FOR_THE_HEAD]
        still = [one for one in mine if not up_to_the_client(parts, row, one)]
        page, link = f"/applications/{number}", lambda one: f"/please-check/{one['finding_id']}"
        if is_late(row, today):
            words = texts.write("due_late", today, day=day(row["due_on"])) if row["due_on"] < today.isoformat() else texts.write("due_today", today, day=day(row["complete_on"]))
            late.append((row["due_on"], Need(row, words, page, len(still))))
        elif question := next((one for one in still if one["finding_kind"] == checking.QUESTION), None):
            asked.append(Need(row, question["what"], link(question), len(still) - 1))
        elif first := next((one for one in still if one["finding_kind"] not in (checking.OPENING, checking.SET_BACK)), None):
            forgotten = number in quiet_ones  # that page also shows the open questions
            to_check.append(Need(row, f"{first['what']} {quiet.sentence(parts)}" if forgotten else first["what"], f"/look-again/{number}" if forgotten else link(first), len(still) - 1))
        elif parts.ai_stopped and form_waits(parts, row):
            to_check.append(Need(row, texts.write("fill_in_by_hand", today), f"{page}/form-by-hand"))
        elif still:
            failed.append(Need(row, still[0]["what"], link(still[0]), len(still) - 1))
        elif number in waits:
            in_the_crm.append(Need(row, file_waits, crm.PLEASE_CHECK))
        elif number in quiet_ones:
            long_ago.append(Need(row, quiet.sentence(parts), f"/look-again/{number}"))

    def with_the_file(need):
        """A more urgent line of the same application says it too, so that no click takes it away."""
        return replace(need, words=f"{need.words} {file_waits}") if need.application["application_id"] in waits else need

    asked, to_check, failed = ([with_the_file(one) for one in listed] for listed in (asked, to_check, failed))
    late = [(due, with_the_file(one)) for due, one in late]
    unsent = len([row for row in messages.for_a_click(parts) if row["application_id"] not in lost])
    if unsent:
        to_check.append(Need(None, f"{unsent} {'message waits' if unsent == 1 else 'messages wait'} for a click", "/messages"))
    checks = len(second_checks.waiting(parts)) if may.leads else 0
    last = [Need(None, f"{checks} {'second check waits' if checks == 1 else 'second checks wait'}", "/done-by-the-ai")] if checks else []
    away = [Need(None, texts.write("checks_not_reached", today), "")] if handover.is_away_for_long(parts) else []
    if may.leads and (end := dates.end_of_holidays(today)):
        last.append(Need(None, texts.write("holidays_end", today, day=day(end.isoformat())), ""))
    if may.leads and (end := dates.end_of_yearly_numbers(today)):
        last.append(Need(None, texts.write("tax_year_ends", today, day=day(end.isoformat())), ""))
    return away + [one for _, one in sorted(late, key=lambda pair: pair[0])] + asked + to_check + failed + in_the_crm + long_ago + last


def is_late(application, today):
    """Every paper is here, and the account should be open by today."""
    return application["stage"] not in (opening.OPEN, closing.CLOSED) and bool(application["due_on"]) and application["due_on"] <= today.isoformat()
