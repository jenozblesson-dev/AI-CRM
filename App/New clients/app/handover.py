"""Passes a complete case to the AML team, and does what its answer says (section 7, step 8).

Every case goes there in the same way and shows the same words. What the AML team thinks is never here: only one of its 4 answers.
Taking a case over there is not in the list of what was done alone, because such a line would show how long the AML team has a case.
"""
import hashlib
import json
from dataclasses import dataclass

from app import aml, checking, closing, files, log, needs, reserve, texts, unusual, working_out
from app.pages import day

WITH_AML, READY = checking.WITH_AML, checking.READY
COLLECTING = checking.GOES_ON, checking.WAITS, checking.WAITS_FOR_CLIENT
CLIENT = "client_id", "client_name", "client_type", "product", "amount", "country", "how_met", "regulated", "source_of_wealth"
PERSON = "person_id", "role", "full_name", "date_of_birth", "nationality", "country", "address", "share_owned", "job"
PAPER = "paper_id", "person_id", "type", "issue_date", "expiry_date", "file"
READ = "full_name", "date_of_birth", "nationality", "address", "issue_date", "expiry_date", "company", "trust"  # and no other value on a paper
LEFT_OUT = "[number left out]"
REFUSED = "refused"  # ends the code of a question about a file that the checks could not use
WHY = {409: "Another file came before under the same number.", 413: "The file is larger than allowed.", 415: "The file is not a PDF, JPG or PNG.", 422: "A National Insurance number stands on it."}
STAYS_THE_SAME = {"client": ("client_name", "country", "product", "amount"), "people": ("person_id", "full_name", "date_of_birth", "address", "country", "share_owned")}


def step(parts, application_id, an_email_waits=False):
    """Does all that can be done now. It is safe to call in every round, because each step is saved with the new stage. an_email_waits: nobody has read it yet, so a complete case waits too."""
    application = _application(parts, application_id)
    if _must_go_at_once(parts, application) or not an_email_waits and _is_complete(parts, application) and not closing.a_file_waits(parts.crm.client(application["client_id"])):
        pass_on(parts, application)
    application = _application(parts, application_id)
    if application["stage"] == WITH_AML:
        _ask(parts, application)


def _application(parts, application_id):
    return next(row for row in parts.database.rows("applications") if row["application_id"] == application_id)


def _is_complete(parts, application):
    """Every paper on the list is right, every detail is confirmed and nothing waits for a person."""
    return application["stage"] == checking.GOES_ON and bool(application["complete_on"])


def _must_go_at_once(parts, application):
    """Document 26: a closed company, or a firm whose permission is not active, with what is there. Only the first time."""
    client = parts.crm.client(application["client_id"])["client"]
    if application["stage"] not in COLLECTING or client["client_type"] != "Company" or last_hand_over(parts, application["application_id"]):
        return False
    return working_out.is_stopped(client)


# When the AML agent cannot be reached

TRY_AGAIN, SAY_SO = 300, 3600  # seconds until the next try, and until New Business reads it


@dataclass(frozen=True)
class Away:
    since: float
    next_try: float


def reach(parts, call):
    """Each call to the AML agent goes through here. After one without an answer, nobody tries again for some minutes."""
    now, away = parts.clock(), parts.aml_away
    if away and now < away.next_try:
        raise aml.NotReached
    try:
        answer = call()
    except aml.NotReached:
        parts.aml_away = Away(away.since if away else now, now + TRY_AGAIN)
        raise
    except (aml.NoCase, aml.FileRefused):
        parts.aml_away = None
        raise
    parts.aml_away = None
    return answer


def is_away_for_long(parts):
    return bool(parts.aml_away) and parts.clock() - parts.aml_away.since >= SAY_SO


# Passing on

def pass_on(parts, application):
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        now = dict(db.execute("SELECT * FROM applications WHERE application_id = ?", [application["application_id"]]).fetchone())  # somebody can have passed it on, or closed it, in this second
        if now["stage"] in (*COLLECTING, WITH_AML, READY):
            _pass_on(parts, db, now, log.TOOL)


def _pass_on(parts, db, application, who):
    """db: the open change. Everything is saved together, or nothing is. Each time, the case gets the next pass number, and only answers with that number count.

    While the AML team has the case already, only the reserved part of the record and the AML agent get the new number, and nothing changes that others see."""
    record, number = parts.crm.client(application["client_id"]), application["application_id"]
    held_back = _held_back(parts, record, number)
    if application["stage"] != WITH_AML:
        _show_that_it_is_there(parts, db, application, record)
    passed = reserve.last_pass(db, number) + 1
    reserve.add(parts, db, reserve.PASSED, who, number, pass_number=passed)
    try:
        reach(parts, lambda: parts.aml.take(case_of(record, number, passed, held_back)))  # last. The same number again only updates the case there, so a stop right after this line does no harm
    except aml.NotReached:
        pass  # the case waits as "Being checked". Asking for the answer shows later that the case is not there yet


def _show_that_it_is_there(parts, db, application, record):
    today, number = parts.today().isoformat(), application["application_id"]
    parts.database.add_inside(db, "hand_overs", application_id=number, handed_on=today, handed_papers=" ".join(one["paper_id"] for one in record["papers"]), handed_data=mark_of(record))
    db.execute("UPDATE applications SET stage = ?, passed_on = ? WHERE application_id = ?", [WITH_AML, today, number])
    log.add(parts, db, "The checks started", log.TOOL, application, day_only=True)


def pass_by_person(parts, finding, account):
    """New Business thinks that something is wrong. Only the reserved part of the record holds the choice.

    The case goes to the AML team with what is there, and looks like every other case. The question closes in the same words as one that went away by itself.
    If the case has been with the AML team before, the question keeps the account closed until the Head of New Business closes it. So it opens again
    when a colleague answered it a second earlier. The answer of the colleague stays as it was saved.
    When the question was passed on before, the second click is only an entry, except when the AML team approved the case in between."""
    who, button = account["person"], checking.TO_THE_AML_TEAM.button
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")  # what stands on the page may be some seconds old
        finding = dict(db.execute("SELECT * FROM findings WHERE finding_id = ?", [finding["finding_id"]]).fetchone())
        application = dict(db.execute("SELECT * FROM applications WHERE application_id = ?", [finding["application_id"]]).fetchone())
        had_it = checking.had_it(db, application["application_id"])
        counts = application["stage"] in (*COLLECTING, WITH_AML, READY) and (checking.is_approved(db, application["application_id"]) or not checking.was_passed(db, finding))
        if counts and not had_it and not finding["decided_on"]:
            checking.close(parts, db, finding, "Nobody", checking.GONE, button, passed_by=who)
        else:
            reserve.about(parts, db, reserve.ANSWERED, who, finding, button)
        if counts and had_it:
            checking.ask_again(parts, db, finding)
        if counts:
            _pass_on(parts, db, application, who)


def only_for_the_head(parts, application, finding):
    """The case has been with the AML team."""
    with parts.database.change() as db:
        return checking.may_be_passed(finding) and checking.had_it(db, application["application_id"])


def case_of(record, application_id, pass_number, held_back=frozenset()):
    """Only what the AML team needs. Never the National Insurance number, a message or a support note, and nothing about who passed the case on. The number stands on the application form, so the form stays here."""
    return {"application_id": application_id, "client_id": record["client"]["client_id"], "pass_number": pass_number, "client": {key: without_the_number(record["client"][key]) for key in CLIENT}, "people": [{key: who[key] for key in PERSON} for who in record["people"]],
            "papers": [{key: paper[key] for key in PAPER} | {"read": {key: value for key, value in paper["read"].items() if key in READ}, "confirmed_by": paper.get("confirmed_by")} for paper in record["papers"] if paper["type"] in needs.FOR_THE_CHECKS and paper["paper_id"] not in held_back]}


def without_the_number(value):
    """A client can write it into their own words."""
    return unusual.NUMBER.sub(LEFT_OUT, value) if isinstance(value, str) else value


def _held_back(parts, record, number):
    """The papers that do not go there: a National Insurance number stands on them and no person said that it is something else, or the checks could not use them."""
    rows = [row for row in parts.database.rows("findings") if row["application_id"] == number and row["finding_kind"] == checking.PAPER]
    refused = {row["paper_id"] for row in rows if row["finding_code"].endswith(f":{REFUSED}")}
    fine = {row["paper_id"] for row in rows if row["finding_code"].endswith(f":{unusual.THE_NUMBER}") and (row["decision"] or "").startswith(checking.LOOKS_FINE)}
    return refused | {paper["paper_id"] for paper in record["papers"] if paper["type"] in needs.FOR_THE_CHECKS and paper["paper_id"] not in fine | refused
                      and unusual.has_the_number(parts.crm.file_of(record["client"]["client_id"], paper["paper_id"]))}


def last_hand_over(parts, application_id):
    return next((row for row in reversed(parts.database.rows("hand_overs")) if row["application_id"] == application_id), None)


def mark_of(record):
    """A short mark that is another one when a name, date of birth, address, country, owner, product or amount changes. The details cannot be read from it."""
    kept = [[record["client"][key] for key in STAYS_THE_SAME["client"]], [[who[key] for key in STAYS_THE_SAME["people"]] for who in record["people"]]]
    return hashlib.sha256(json.dumps(kept, ensure_ascii=False).encode()).hexdigest()


# The answer

IN_THE_RECORD = {aml.APPROVED: "The checks are done", aml.MORE: "More papers are needed"}


def last_pass(parts, number):
    with parts.database.change() as db:
        return reserve.last_pass(db, number)


def _ask(parts, application):
    number = application["application_id"]
    passed = last_pass(parts, number)

    def again():
        record = parts.crm.client(application["client_id"])
        return reach(parts, lambda: parts.aml.take(case_of(record, number, passed, _held_back(parts, record, number))))

    try:
        try:
            given = reach(parts, lambda: parts.aml.answer(application["client_id"]))
        except aml.FilesWanted as wanted:
            return _send_files(parts, application, number, passed, wanted.papers)
        except aml.NoCase:  # the tool stopped before the AML agent had the case, or that agent was away or started again
            return again()
        if given.answer == aml.PHONE and given.pass_number <= passed:  # this one counts with every pass number
            _phone_first(parts, number, given)
        if given.pass_number < passed:  # it was away when the case was passed on again
            return again()
    except aml.NotReached:
        return None
    if given.pass_number > passed:  # the AML agent got the case, and then the new number could not be saved here
        return pass_on(parts, application)
    if given.answer in (aml.CHECKING, aml.PHONE):
        return  # nothing new
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")  # somebody can click in this second, so both are looked at here
        [stage] = db.execute("SELECT stage FROM applications WHERE application_id = ?", [number]).fetchone()
        if stage != WITH_AML or given.pass_number != reserve.last_pass(db, number):
            return
        parts.database.add_inside(db, "aml_answers", application_id=number, aml_answer=given.answer, answered_on=parts.today().isoformat(), approval_number=given.approval_number or None)
        log.add(parts, db, IN_THE_RECORD[given.answer], log.THE_CHECKS, number, given.approval_number)
        if given.answer == aml.MORE:
            _more_papers(parts, db, application, given.papers)
        else:
            go_on(db, application) if application["complete_on"] else _collect(parts, db, number)


def _send_files(parts, application, number, passed, wanted):
    """Only files that belong to the case. So the application form never goes there, whoever asks for it."""
    client_id, refused = application["client_id"], []
    record = parts.crm.client(client_id)
    for paper in case_of(record, number, passed, _held_back(parts, record, number))["papers"]:
        if paper["paper_id"] in wanted:
            data = files.read(parts.crm.file_of(client_id, paper["paper_id"]), files.PAPER)
            try:
                reach(parts, lambda: parts.aml.send_file(client_id, paper["paper_id"], paper["file"], data))
            except aml.FileRefused as why:
                refused.append((paper, why.number))
    if refused:
        _show_the_refused(parts, application, record, refused)


def _show_the_refused(parts, application, record, refused):
    """A person looks at these files, and the case goes on without them. The same file is never sent again."""
    names = {who["person_id"]: who["full_name"] for who in record["people"]}
    with parts.database.change() as db:
        for paper, why in refused:
            whose = f" of {names[paper['person_id']]}" if paper["person_id"] in names else ""
            checking.add(parts, db, application["application_id"], checking.PAPER, f"This file can't be used for the checks. {WHY[why]} Ask the client for another copy.", about=f"{paper['type']}{whose}",
                         finding_code=f"paper:{paper['paper_id']}:{REFUSED}", paper_id=paper["paper_id"])
    pass_on(parts, application)


def _phone_first(parts, number, given):
    """The AML team phones the Head of New Business, and records the call in its own section. Here the case stays "Being checked", as if there was no answer yet.
    Only the reserved part holds that the answer came, once for each pass."""
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if not reserve.asked_for_a_call(db, number, given.pass_number):
            reserve.add(parts, db, reserve.CALL, log.THE_AML_TEAM, number, pass_number=given.pass_number)


def go_on(db, application):
    db.execute("UPDATE applications SET stage = ? WHERE application_id = ?", [READY, application["application_id"]])


def _collect(parts, db, number):
    """The stage for what is still missing."""
    db.execute("UPDATE applications SET stage = ? WHERE application_id = ?", [checking.GOES_ON, number])
    checking.set_stage(parts, db, number)


def _more_papers(parts, db, application, papers):
    """Each one is a new row, also a photo ID that is there already. So no earlier row and no earlier mark changes. No reason is given anywhere."""
    people = parts.crm.client(application["client_id"])["people"]
    whose = people[0]["person_id"] if len(people) == 1 else None
    for kind in papers:
        parts.database.add_inside(db, "needed_papers", application_id=application["application_id"], person_id=whose, type=kind, state=needs.NEEDED, wrong_times=0, came_again=0, ask_on_portal=needs.NO, asked_by=needs.AML_TEAM)
    _collect(parts, db, application["application_id"])


# What the pages show

def sentence(parts, application):
    """The words at the top of the page, the same for every case that is being checked."""
    return texts.write("being_checked", parts.today(), day=day(application["passed_on"])) if application["stage"] == WITH_AML else ""
