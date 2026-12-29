"""The reserved part of the record: steps that would show that somebody was worried about a client.

Only the MLRO and the Senior AML Analyst read it, on the page "Reserved entries". Other parts of this tool may add an entry,
or ask the few questions at the end of this file, and nothing more. So no other page, count, list, message or text for the AI model can use it.

An entry holds who, when, which application, which question and which button. It never holds a reason, a client's words or free text, and there is no field for them.
It is saved together with the step. When it cannot be saved, the step is not saved either.

One limit: it is in the same file on the laptop as everything else. Whoever can open that file outside the tool can read it.
"""
from app.chain import Chain

RESERVED = Chain("reserved", "at", "application", "question", "kind", "step", "button", "who", "pass_number", "phoned_by", "spoke_to", "phoned_at", "about_entry")
make, entries, entries_in, first_changed = RESERVED.make, RESERVED.entries, RESERVED.entries_in, RESERVED.first_changed

CAME_UP, OPENED, OPENED_PAPER, REFUSED = "Question came up", "Opened the question", "Opened the paper of the question", "Answer was refused"
ANSWERED, CLOSED_ITSELF, CHOSE = "Answered the question", "Question closed by itself", "Chose what a reply is about"
PASSED, CALL = "Passed the case to the AML team", 'The AML team answered "Phone the AML team"'
NOT_WRITTEN = "A message to the client was refused"
PHONED, SEEN, LOOKED = "Recorded the call to the AML team", "Marked a pass as seen", "Opened the reserved entries"
STEPS = CAME_UP, OPENED, OPENED_PAPER, REFUSED, ANSWERED, CLOSED_ITSELF, CHOSE, PASSED, CALL, NOT_WRITTEN, PHONED, SEEN, LOOKED


def add(parts, db, step, who, application_id="", **more):
    """A step that belongs to no question. more: pass_number for a pass and for "Phone the AML team", about_entry for "Seen", kind and button for the kinds of a reply."""
    _add(parts, db, step, who, application_id, **more)


def about(parts, db, step, who, finding, button=""):
    """button: the words on the button, and never what a person typed."""
    _add(parts, db, step, who, finding["application_id"], question=finding["finding_id"], kind=finding["finding_kind"], button=button)


def phoned(parts, db, who, call, finding):
    """A call to the AML team, before this question is closed. call: a checking.Call, and all of it was chosen from lists."""
    _add(parts, db, PHONED, who, finding["application_id"], question=finding["finding_id"], kind=finding["finding_kind"], phoned_by=call.phoned_by, spoke_to=call.spoke_to, phoned_at=f"{call.day} {call.time}")


def _add(parts, db, step, who, application_id, **more):
    if step not in STEPS:
        raise ValueError("This is not one of the fixed steps.")
    facts = dict.fromkeys(RESERVED.fields[:-1], "") | {name: str(value) for name, value in more.items()}
    RESERVED.add(db, **facts | dict(at=parts.moment(), application=application_id, step=step, who=who))


# What other parts may ask


def holds(db, finding_id):
    """Whether this question belongs here. That is decided once, when it comes up."""
    return db.execute("SELECT 1 FROM reserved WHERE question = ?", [finding_id]).fetchone() is not None


def came_up_on(db, finding_id):
    """The day, such as 2027-01-04. A call about this question cannot be older."""
    return db.execute("SELECT MIN(at) FROM reserved WHERE question = ? AND step = ?", [finding_id, CAME_UP]).fetchone()[0].partition(" ")[0]


def asked_for_a_call(db, application_id, pass_number):
    """Whether "Phone the AML team" with this number is in the record already."""
    return db.execute("SELECT 1 FROM reserved WHERE application = ? AND step = ? AND pass_number = ?", [application_id, CALL, str(pass_number)]).fetchone() is not None


def last_pass(db, application_id):
    """How often this case went to the AML team. Only the AML agent gets this number, and an answer counts only when it has it."""
    return db.execute("SELECT COALESCE(MAX(CAST(pass_number AS INTEGER)), 0) FROM reserved WHERE application = ? AND step = ?", [application_id, PASSED]).fetchone()[0]


def was_answered(db, finding_id, button):
    """Whether somebody used this button for this question. It decides only whether the question is open and whether the case gets a new pass number."""
    return db.execute("SELECT 1 FROM reserved WHERE question = ? AND button = ?", [finding_id, button]).fetchone() is not None
