"""The loop: once a minute it looks at each new client and does the next step that the rules allow. Each step is saved before the next one."""
import logging

from app import ai_record, checking, closing, early, files, form, gate, handover, library, log, messages, opening, reading, replies, working_out
from app.model import ModelStopped
from app.second_reader import NoSecondReader
from app.working_out import FORM, latest_form

READING_RULES = "pension_first_payment", "isa_first_payment"  # the documents that say what the form asks


def run_once(parts):
    """A problem with one client does not stop the others. It is reported after all of them had their turn."""
    problems, model_answers = [], True
    may_send = not library.problems(parts.today())  # with other versions of the company documents nothing is sent, closed or opened
    waiting = parts.crm.waiting_forms()  # asked before the clients, so that a form that a person confirms during this round is not forgotten
    for client_id in parts.crm.new_clients():
        try:
            take_over(parts, client_id)
        except Exception as problem:
            problems.append(problem)
    for given in waiting:
        try:
            early.read(parts, given)
        except (ModelStopped, NoSecondReader) as problem:
            model_answers = _no_reader(parts, problem)
            break
        except Exception as problem:
            problems.append(problem)
    working_out.set_missing_due_dates(parts)
    for application in parts.database.rows("applications"):
        if application["stage"] == closing.CLOSED:
            try:
                closing.look_for_replies(parts, application)
            except Exception as problem:
                problems.append(problem)
        try:
            if application["stage"] in replies.READ_IN:
                replies.follow_the_crm(parts, application)
            if application["stage"] in replies.READ_IN and model_answers:
                read_the_replies(parts, application)
            if application["stage"] == handover.WITH_AML:
                working_out.look_at_papers(parts, application, parts.crm.client(application["client_id"]))
            if application["stage"] in (handover.WITH_AML, handover.READY):
                further(parts, application, may_send)
            if application["stage"] not in (checking.GOES_ON, checking.WAITS, checking.WAITS_FOR_CLIENT):
                continue
            record = parts.crm.client(application["client_id"])
            checking.check_contact(parts, application, record)
            read_the_form(parts, application, record, model_answers)
            record = parts.crm.client(application["client_id"])  # the AI model can read for half a minute, and papers arrive in that time
            if working_out.work_out(parts, application, record):
                write(parts, application, may_send)
                further(parts, application, may_send)
        except (ModelStopped, NoSecondReader) as problem:
            model_answers = _no_reader(parts, problem)
        except Exception as problem:
            problems.append(problem)
    if not problems:
        early.forget_unused(parts, waiting)
    if problems:
        raise ExceptionGroup("Some clients could not be handled in this round", problems)


def _no_reader(parts, problem):
    """Whether the AI model still answers. Without the second tool, the emails can go on."""
    logging.warning("New forms wait, because one of the two readers does not answer: %r", problem)
    parts.ai_stopped = isinstance(problem, ModelStopped)
    return not parts.ai_stopped


def read_the_replies(parts, application):
    replies.step(parts, application, parts.crm.client(application["client_id"]))
    replies.follow_the_crm(parts, application)


def write(parts, application, may_send):
    """While an email of this client is not read, nothing goes out. It could say that the client wants to stop."""
    record = parts.crm.client(application["client_id"])
    if may_send and not an_email_waits(parts, application, record):
        messages.step(parts, application["application_id"], record)


def an_email_waits(parts, application, record):
    return application["stage"] in replies.READ_IN and bool(replies.unread(parts, application, record))


def further(parts, application, may_send):
    """From the AML team to the open account. Each step looks at the stage itself."""
    number = application["application_id"]
    handover.step(parts, number, an_email_waits(parts, application, parts.crm.client(application["client_id"])))
    if may_send:
        opening.step(parts, number)
    write(parts, application, may_send)  # when the AML team asked for more papers


def take_over(parts, client_id):
    """One application for each client. It is safe to call again, because the check and the new row are saved together."""
    client = parts.crm.client(client_id)["client"]
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM applications WHERE client_id = ?", [client_id]).fetchone():
            return
        number = f"AP-{db.execute('SELECT COUNT(*) FROM applications').fetchone()[0] + 1:04d}"
        parts.database.add_inside(db, "applications", application_id=number, client_id=client_id, stage="New",
                                  received_on=client["client_since"] or parts.today().isoformat())
        log.add(parts, db, "Took over the client", log.TOOL, number)


def read_the_form(parts, application, record, model_answers=True):
    """Each file is read once, and once more when a person says that the sentences for the AI in it are fine."""
    number, client = application["application_id"], record["client"]
    paper = latest_form(record)
    if not paper or any(row["application_id"] == number and row["paper_id"] == paper["paper_id"] for row in parts.database.rows("form_details")):
        return
    about_this_file = about_the_form(parts, number, paper)
    if any(row["decision"] not in (checking.USE_FORM, checking.GONE) for row in about_this_file):
        return
    file = parts.crm.file_of(client["client_id"], paper["paper_id"])
    if known := early.take(parts, client, file):
        return _save(parts, number, client, paper, known.read, gate.may_work_alone(parts, gate.READING), known)
    if not model_answers:
        return
    seen = [sentence for row in about_this_file if row["decision"] == checking.USE_FORM for sentence in row["sentences"].split("\n")]
    try:
        read = parts.read(file, client, parts.ask, seen)
    except form.NotTheForm:
        with parts.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            checking.add(parts, db, number, checking.NOT_OURS, "This file is not our application form, or it cannot be read.", paper_id=paper["paper_id"])
        return
    if read.orders:
        with parts.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            checking.add(parts, db, number, checking.ORDER, "The form tells the AI what to do", paper_id=paper["paper_id"], sentences="\n".join(read.orders))
            ai_record.done_alone(parts, db, gate.READING, "Did not use the application form, because it gives an order to the AI", client["client_id"], FORM, "None", ai_record.BOTH)
        return
    _save(parts, number, client, paper, read, gate.may_work_alone(parts, gate.READING))


def about_the_form(parts, number, paper):
    """What a person was asked about this file as a whole."""
    return [row for row in parts.database.rows("findings")
            if row["application_id"] == number and row["paper_id"] == paper["paper_id"] and row["finding_kind"] in (checking.ORDER, checking.NOT_OURS)]


def _save(parts, number, client, paper, read, alone, known=early.Early()):
    """The values, the things to look at and the line about the work of the AI are saved together, or none of them. A new form takes the place of an old one.
    known: what a person chose in the CRM already, when the scan was confirmed there."""
    to_check = read.differences if alone else reading.all_to_check(read)
    details = read.details if alone else dict.fromkeys(read.details)
    used = sum(value is not None for value in details.values())
    chosen, to_check = [one for one in to_check if one.key in known.answers], [one for one in to_check if one.key not in known.answers]
    details = details | {one.key: known.answers[one.key] for one in chosen}
    names = parts.database.fields.parts["form_details"].fields
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        for old in checking.open_ones(parts):
            if old["application_id"] == number and old["finding_kind"] == checking.VALUE:
                checking.close(parts, db, old, "Nobody", "A new form came")
                files.delete(checking.picture_of(parts, old), files.PICTURE)
        db.execute("DELETE FROM form_details WHERE application_id = ?", [number])
        private = next((one for one in to_check if one.key in reading.PRIVATE), None)
        parts.database.add_inside(db, "form_details", application_id=number, paper_id=paper["paper_id"], read_seconds=round(read.seconds, 1), **details,
                                  ni_by_model=private.by_model if private else None, ni_by_second=private.by_second if private else None)
        for one in to_check:
            both = {} if one is private else dict(by_model=one.by_model, by_second=one.by_second)
            checking.add(parts, db, number, checking.VALUE, f"{names[one.key].name}: {'the two reading tools do not agree' if alone else 'a person must confirm it'}",
                         paper_id=paper["paper_id"], form_field=one.key, picture=read.paper.picture_of(one.key) if read.paper.is_picture else None, **both)
        log.add(parts, db, "Read the application form", log.by_model(), number, paper["paper_id"], READING_RULES)
        if used:
            ai_record.done_alone(parts, db, gate.READING, f"Read {used} parts of the application form", client["client_id"], FORM, "Two reading tools found the same value", ai_record.BOTH)
        for one in chosen:
            checking.line_about_value(parts, db, {"client_id": client["client_id"], "application_id": number}, one.key, one.by_model, known.answers[one.key], known.who, times=known.times)
        if known.form_id:
            if known.who:
                log.add(parts, db, "Confirmed the rest of the form together with the scan", known.who, number, paper["paper_id"])
            early.forget(parts, [known.form_id], db)
    if known.form_id:
        early.delete_pictures(parts, [known.form_id])
