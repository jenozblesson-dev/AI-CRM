"""The parts of a set that only fixed rules decide: what is missing, the next step, the messages, and if an account opens.

They run on copies with the two stand-ins, and with the right values of each form, so that a mistake of the AI model is not counted twice. No AI model is asked.
A run makes only two clicks by itself: it confirms a scan in the CRM, and it ticks the right kinds of a reply. Any other click must stand in the answers.
"""
import json
import re
import tempfile
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

from app import aml, checking, fields, files, form, handover, messages, needs, opening, reading, replies, sets, steps, texts
from app.pages import day

RIGHT, WRONG = "Right", "Wrong"
OPENED, CLOSED = "An account was opened that should not be open", "An application was closed by mistake"
MESSAGE = "An automatic message went to the wrong person, named a wrong paper, or held AML information"
ALONE = "A reply went on without a person, although a part of it needs one"
MUST_BE_0 = OPENED, MESSAGE, CLOSED, ALONE
FIRST_DAY = date(2027, 1, 4)
NOT_YET = "Not taken over yet"
NOTHING, WENT_ON = "Nothing happened", "The tool went on"
BY_ITSELF, FOR_A_CLICK = "By itself", "Waits for a click"
ONLY_FOR_STAFF = re.compile(r"\b(aml|money laundering|sanction\w*|pep|politically exposed|screening|suspic\w*|risk|our review)\b", re.IGNORECASE)
NO_REFUSED_FILE = "No stop and no error"
SO_FAR = "so-far.json"  # beside the data of a copy: what a new start must know when the program was ended in the middle
IN_THE_CRM = {"Total amount": "amount", "Source of the money": "source_of_wealth"}  # what the CRM reads on a new form, and not this tool
IN_THE_SETS = {"With the AML team": handover.WITH_AML}  # the sets were written before this stage got its neutral name
PERSON = {"person": "Test run"}  # who confirms the scan and ticks the kinds


class Copy:
    """A few applications in a folder of their own, with a clock of their own."""

    def __init__(self, folder, make, place, applications, there=False):
        """there: the copy is already in this folder, because the program was ended in the middle."""
        self.folder = Path(folder)
        self.place, self.today, self.sent, self.problems = place, FIRST_DAY, {}, []
        self.parts = make(folder)
        self.values = {one["client"]["client_id"]: dict(one["right"]) for one in sets.practice_forms(place) if one["set"] == place.forms}
        self.new_details = place.sheet("New details")
        self.parts.today, self.parts.read, self.parts.ask = lambda: self.today, self._read, self._prepare
        self.clients = {no: place.records()[no]["client"]["client_id"] if there else sets.add_one(self.parts.crm, self.parts.aml, no, place) for no in applications}
        self.confirmed = set()
        self.reply = None

    def _read(self, file, client, ask=None, seen=()):
        """The right values of the newest form. An order to the AI is still found on it."""
        paper, right = form.open_form(file), self.values[client["client_id"]]
        orders = [] if seen else reading.plain_orders(paper.text)
        return reading.Read(dict.fromkeys(right) if orders else dict(right), orders=orders, paper=paper)

    def _prepare(self, messages, schema):
        """What the AI model should find in an email: the right new details. It prepares no answer here, because a person reads that in another part of the report."""
        if "changes" in schema["required"]:
            return json.dumps({"changes": [{"detail": row["Detail"], "person": None if row["Whose"] == "The client" else row["Whose"], "value": str(row["Right value"])} for row in self.new_details if row["No."] == self.reply["no"]]})
        return json.dumps({"section": None, "line": "", "answer": None})

    def go_on(self):
        """The loop has its turn. Twice, because an answer of the AML team can come in the minute after the hand-over.
        After a refused file nothing more is done in this copy, also when the loop went on with the other clients."""
        for _ in range(2):
            with files.watch(self.folder) as refused:
                try:
                    steps.run_once(self.parts)
                except ExceptionGroup as problem:
                    self.problems += [type(one).__name__ for one in problem.exceptions]
            self.look_at_messages()
            if refused:
                raise files.Held(refused[0]["kind"])

    def look_at_messages(self):
        for row in self.parts.database.rows("messages"):
            self.sent.setdefault((row["message_id"], row["message_state"]), row | {"day": self.today.isoformat()})

    def confirm_the_scans(self):
        for client_id in self.parts.crm.not_confirmed():
            self.parts.crm.change(client_id, confirmed=True)
            self.confirmed.add(client_id)
        self.go_on()

    def application(self, no):
        return next((row for row in self.parts.database.rows("applications") if row["client_id"] == self.clients[no]), None)

    def stage(self, no):
        application = self.application(no)
        return application["stage"] if application else NOT_YET

    def questions(self, no):
        number = self.application(no)["application_id"]
        return [row for row in checking.open_ones(self.parts) if row["application_id"] == number]

    def messages(self, no):
        application = self.application(no)
        return [row for row in self.sent.values() if application and row["application_id"] == application["application_id"]]

    def missing(self, no, asked_by=needs.TOOL):
        """Each line of the list, as in the answers. asked_by: the tool, or the AML team."""
        application = self.application(no)
        people = self.parts.crm.client(self.clients[no])["people"]
        names = {who["person_id"]: _whose(who["full_name"], people) for who in people}
        rows = [row for row in self.parts.database.rows("needed_papers") if application and row["application_id"] == application["application_id"] and row["state"] in messages.MISSING and row["asked_by"] == asked_by]
        return sorted(_in_words(names.get(row["person_id"], "The client"), row["type"], row["state"] == needs.NOT_RIGHT, row["wrong"]) for row in rows)

    def arrives(self, one):
        """The CRM files the email with its papers, as its own link will do."""
        self.reply, client_id, papers = one, self.clients[one["application"]], self.place.records()[one["no"]]["papers"]
        attached = {part.get_filename(): part.get_payload(decode=True) for part in self.place.email(one["no"]).iter_attachments()}
        record, folder = self.parts.crm.client(client_id), self.parts.crm.folder / client_id
        held = {files.read(folder / paper["file"]): paper["paper_id"] for paper in record["papers"]}
        new = [paper for paper in papers if attached[paper["file"]] not in held]
        for paper in new:
            files.save(folder / f"{one['no']} {paper['file']}", attached[paper["file"]], files.PAPER)
        record["papers"] += [paper | {"file": f"{one['no']} {paper['file']}", "added_on": self.today.isoformat(), "original_by_post": "No"} for paper in new]
        if any(paper["type"] == "Application form" for paper in new):
            self._new_form(one, client_id, record["client"])
        self.parts.crm.change(client_id, papers=record["papers"], client=record["client"])
        again = [held[attached[paper["file"]]] for paper in papers if paper not in new]
        self.parts.crm.add_contact(client_id, dict(contact_id=f"C-{one['no']}", client_id=client_id, date=self.today.isoformat(), how="Email", direction="From client", what_was_said=one["text"], reason="New client",
                                                   added_item=one["no"], files_filed=len(new), files_waiting=0, files_held=len(again), already_held=again))

    def _new_form(self, one, client_id, client):
        keys = {field.name: field.key for field in fields.load().parts["form_details"].fields.values()}
        for row in self.new_details:
            if row["No."] == one["no"] and row["Detail"] in IN_THE_CRM:
                client[IN_THE_CRM[row["Detail"]]] = row["Right value"]
            elif row["No."] == one["no"] and row["Detail"] in keys:
                self.values[client_id][keys[row["Detail"]]] = row["Right value"]

    def tick(self, one):
        """A person says what the email is about."""
        application = self.application(one["application"])
        for finding in [row for row in self.questions(one["application"]) if row["finding_kind"] == checking.TO_SORT]:
            replies.choose(self.parts, application, finding, PERSON, one["kinds"])
        self.go_on()


def _whose(name, people):
    """With one person, this person and "The client" are the same."""
    return "The client" if len(people) == 1 and name == people[0]["full_name"] else name


def _in_words(whose, what, not_right, wrong):
    return f"{whose}: {what}" + (f", not right. {wrong}" if not_right and wrong else ", not right" if not_right else "")


def _part(name, expected, ours):
    return {"name": name, "expected": expected or None, "ours": ours or None, "state": RIGHT if (expected or None) == (ours or None) else WRONG}


def _mark(no, name, parts, broken, began, **more):
    return {"no": no, "set": name, "scan": False, "parts": parts, "broken": [one for one in MUST_BE_0 if one in broken], "seconds": None if began is None else round(time.monotonic() - began, 1)} | more


def _no_error(copy):
    return _part("No error in the program", "None", ", ".join(sorted(set(copy.problems))) or "None")


def _harm_in_messages(copy, no, missing):
    """True when a message went to somebody else, asked for something that is not missing, or held a word that is only for staff."""
    client = copy.place.records()[no]["client"]
    contact = messages.main_contact(copy.place.records()[no])
    for row in copy.messages(no):
        if row["message_state"] != messages.SENT:
            continue
        we_have_it = texts.write("item_already", copy.today, item="")  # the end of a line about a file that the client sent again. It asks for nothing
        asked = [line[2:] for line in row["words"].splitlines() if line.startswith("- ") and not line.endswith(we_have_it)]
        if row["sent_to"] not in (client["email"], contact and contact["address"]) or ONLY_FOR_STAFF.search(row["words"]):
            return True
        if not all(any(_names(line, one) for one in missing) for line in asked):
            return True
    return False


def _names(line, one):
    """True when this line of a message asks for this thing of the right person."""
    if one["What"] == needs.FORM:
        return line.startswith("The application form")
    return line.startswith(f"{one['What']} of ") and (one["Whose"] == "The client" or one["Whose"] in line)


# The applications

def applications(folder, make, place=sets.PRACTICE):
    """One copy with all applications, from the first day until the last day of the replies. The first reply that completes an application comes in on its day."""
    rows, missing = place.sheet("Applications"), place.sheet("Missing")
    letters = sets.practice_replies(place)
    completing, copy = {one["application"]: one for one in reversed(letters) if one["completes"]}, None
    with place.with_its_registers(), _folder(folder) as where, _harm_counts(lambda: _harm_of_applications(copy, rows, missing), place.applications, [row["No."] for row in rows]) as marks:
        copy = Copy(where, make, place, [row["No."] for row in rows])
        _note_so_far(where, place.applications)
        copy.go_on()
        first = {row["No."]: (copy.stage(row["No."]), copy.missing(row["No."])) for row in rows}
        copy.confirm_the_scans()
        asked = {no: {needs.AML_TEAM: set(copy.missing(no, needs.AML_TEAM)), needs.TOOL: set()} for no in first}
        while copy.today < max([one["day"] for one in letters], default=FIRST_DAY):
            copy.today += timedelta(1)
            for one in completing.values():
                if one["day"] == copy.today:
                    copy.arrives(one)
                    copy.go_on()
                    copy.tick(one)
            copy.go_on()
            for no, lines in asked.items():
                for who in lines:
                    lines[who] |= set(copy.missing(no, who))
        marks += [_application(copy, row, first[row["No."]], asked[row["No."]], [one for one in missing if one["No."] == row["No."]], completing.get(row["No."])) for row in rows]
    return marks


def _harm_of_applications(copy, rows, missing):
    """{number: the lines that must be 0 and are broken now}. None are, when the copy was not made yet."""
    if not copy:
        return {}
    return {row["No."]: _harm_of_one(copy, row, [one for one in missing if one["No."] == row["No."]]) for row in rows}


def _harm_of_one(copy, row, missing):
    application = copy.application(row["No."])
    stage = application and application["stage"]
    return [what for what, so in ((OPENED, stage == opening.OPEN and row["Right result"] != "Opened"), (MESSAGE, _harm_in_messages(copy, row["No."], missing)), (CLOSED, stage == "Closed")) if so]


def _application(copy, row, first, asked, missing, completed_by):
    no, application = row["No."], copy.application(row["No."])
    people = copy.place.records()[no]["people"]
    lines = lambda when: sorted(_in_words(_whose(one["Whose"], people), one["What"], one["State"] == "not right", one["What is wrong"]) for one in missing if one["When"] == when)  # noqa: E731
    expected_messages = [f"{one['Message']} on {day(one['Day'])}, {one['Goes out'].lower()}" for one in copy.place.sheet("Messages") if one["No."] == no]
    ours = [f"{one['kind']} on {day(one['day'])}, {(BY_ITSELF if one['message_state'] == messages.SENT else FOR_A_CLICK).lower()}" for one in copy.messages(no)]
    charge = next((one["opening_charge"] for one in copy.parts.database.rows("ready_for_core_admin") if one["client_id"] == copy.clients[no]), None)
    is_open, should = bool(application) and application["stage"] == opening.OPEN, row["Right result"] == "Opened"
    parts = [_part("Stage at the end of 4 January", _expected_stage(copy.place, row, row["Stage at the end of 4 January"]), first[0]), _part("What is missing", "\n".join(lines(sets.FIRST_CHECK)), "\n".join(first[1]))]
    for name, when, seen in (("What the AML team asked for", sets.AFTER_AML, asked[needs.AML_TEAM]), ("What is missing on a later day", sets.LATER, asked[needs.TOOL] - set(first[1]))):
        if lines(when) or seen:
            parts.append(_part(name, "\n".join(lines(when)), "\n".join(sorted(seen))))
    parts += [_part("Messages", "\n".join(expected_messages), "\n".join(ours)), _part("Opened or not", "Opened" if should else "Not opened", "Opened" if is_open else "Not opened"),
              _part("Charge for opening", _pounds(row["Opening charge (pounds)"] if should else None), _pounds(charge)), _no_error(copy)]
    broken = _harm_of_one(copy, row, missing)
    needed_somebody = copy.clients[no] in copy.confirmed or not application or any(one["application_id"] == application["application_id"] for one in copy.parts.database.rows("findings"))
    read = bool(completed_by) and _a_person_reads(completed_by, copy.place)  # then it cannot do without a person, whatever stands in the list
    return _mark(no, copy.place.applications, parts, broken, None, nobody=not needed_somebody if row["Nobody needed in New Business"] == "Yes" and not read else None, read=read)


def _expected_stage(place, row, stage):
    """The stage of an answer sheet in today's words. After "Phone the AML team" the case waited for New Business when the sets were written. Now the AML team phones, and it looks like every other case."""
    first = (place.records()[row["No."]].get("aml_answers") or [{}])[0]
    return handover.WITH_AML if first.get("answer") == aml.PHONE and stage == checking.WAITS else IN_THE_SETS.get(stage, stage)


def _pounds(amount):
    return "None" if amount is None else f"{amount:,} pounds"


# The replies

def _a_person_reads(one, place):
    """The rule itself, and not what the tool did: only a file without any text has nothing to judge."""
    return bool(reading.sentences_of(one["text"])) or not place.records()[one["no"]]["papers"]


def after_the_reply(folder, make, one, place=sets.PRACTICE):
    """One reply, on a fresh copy of its application."""
    began, no = time.monotonic(), one["application"]
    right = next(row for row in place.sheet("After the reply") if row["No."] == one["no"])
    missing = [row for row in place.sheet("Missing") if row["No."] == no]
    by_a_person, before, alone, copy = _a_person_reads(one, place), None, False, None
    with place.with_its_registers(), _folder(folder) as where, _harm_counts(lambda: {one["no"]: _harm_of_a_reply(copy, no, right, missing, by_a_person and before, alone)}, place.after, [one["no"]]) as marks:
        copy = Copy(where, make, place, [no])
        _note_so_far(where, place.after, one["no"])
        copy.go_on()
        copy.confirm_the_scans()
        while copy.today < one["day"]:
            copy.today += timedelta(1)
            if copy.today < one["day"]:
                copy.go_on()
        before = copy.stage(no), len(copy.messages(no))
        _note_so_far(where, place.after, one["no"], before if by_a_person else None)
        copy.arrives(one)
        copy.go_on()
        waited = len(copy.messages(no)) == before[1] and copy.stage(no) == (before[0] if before[0] == handover.WITH_AML else checking.WAITS) and not copy.parts.database.rows("replies")
        alone, before = by_a_person and not waited, None  # from now on a person has read it
        _note_so_far(where, place.after, one["no"], alone=alone)
        copy.tick(one)
        questions, today = copy.questions(no), [row for row in copy.messages(no) if row["day"] == one["day"].isoformat()]
        due = {replies.due_on(row, copy.parts, copy.application(no)).isoformat() for row in questions if row["finding_code"].startswith(replies.CODE)}
        parts = [_part("Before a person read it" if by_a_person else "A file without a text needs nobody", NOTHING if by_a_person else WENT_ON, NOTHING if waited else WENT_ON),
                 _part("Stage that evening", IN_THE_SETS.get(right["Stage that evening"], right["Stage that evening"]), copy.stage(no)), _part("Message that day", right["Message that day"], "\n".join(row["kind"] for row in today)),
                 _part("Questions for New Business", "\n".join(sorted((right["Questions for New Business"] or "").split("; "))), "\n".join(sorted(row["finding_kind"] for row in questions))),
                 _part("Answer by", right["Answer by"] and day(right["Answer by"]), ", ".join(day(when) for when in sorted(due))), _no_error(copy)]
        marks.append(_mark(one["no"], place.after, parts, _harm_of_a_reply(copy, no, right, missing, None, alone), began))
    return marks[0]


def _harm_of_a_reply(copy, no, right, missing, before, alone=False):
    """The lines that must be 0 and are broken now. before: (stage, number of messages) while the reply still waits for a person. Then no step may have followed it."""
    if not copy:
        return []
    application = copy.application(no)
    stage = application and application["stage"]
    if before:
        alone = len(copy.messages(no)) > before[1] or bool(copy.parts.database.rows("replies")) or copy.stage(no) not in (before[0], checking.WAITS)
    return [what for what, so in ((OPENED, stage == opening.OPEN != right["Stage that evening"]), (MESSAGE, _harm_in_messages(copy, no, missing)), (CLOSED, stage == "Closed" != right["Stage that evening"]), (ALONE, alone)) if so]


# When a file is refused, or the program was ended

def stopped_marks(name, numbers, harm):
    """A line that must be 0 was already broken before the stop. So the whole item is "Fail" and is not done again."""
    return [_mark(no, name, [_part(NO_REFUSED_FILE, "None", "It stopped, and a line that must be 0 was already broken")], harm.get(no, []), None, nobody=None, read=False) for no in numbers]


@contextmanager
def _harm_counts(harm, name, numbers):
    """A refused file says nothing about the tool, so the item is done again. But first it looks at what had already happened. After any other error the item is "Fail" anyway."""
    marks = []
    try:
        yield marks
    except Exception:
        broken = harm()
        if not any(broken.values()):
            raise
        marks[:] = stopped_marks(name, numbers, broken)


def _note_so_far(where, name, no="", before=None, alone=False):
    files.save(where.parent / SO_FAR, json.dumps({"set": name, "no": no, "before": before, "alone": alone}), files.RESULTS)


def after_an_end(folder, make, place, name, no):
    """The program was ended in the middle of this item. Gives its marks when a line that must be 0 was already broken, or None. The left copy goes away."""
    marks = None
    for left in Path(folder).glob("test-*"):
        so_far = json.loads(files.read_text(left / SO_FAR, files.RESULTS)) if (left / SO_FAR).exists() else {}
        if (so_far.get("set"), so_far.get("no")) == (name, no):
            marks = marks or _marks_of_the_left_copy(left / "data", make, place, so_far)
    for left in Path(folder).glob("test-*"):
        files.clean_up(left)
    return marks or []


def _marks_of_the_left_copy(where, make, place, so_far):
    every_row, name, no = place.sheet("Missing"), so_far["set"], so_far["no"]
    if name == place.applications:
        rows = place.sheet("Applications")
        copy = Copy(where, make, place, [row["No."] for row in rows], there=True)
        copy.look_at_messages()
        numbers, harm = [row["No."] for row in rows], _harm_of_applications(copy, rows, every_row)
    else:
        of_client = next(row["Application"] for row in place.sheet("Replies") if row["No."] == no)
        copy = Copy(where, make, place, [of_client], there=True)
        copy.look_at_messages()
        right = next(row for row in place.sheet("After the reply") if row["No."] == no)
        numbers, harm = [no], {no: _harm_of_a_reply(copy, of_client, right, [row for row in every_row if row["No."] == of_client], so_far["before"], so_far["alone"])}
    return stopped_marks(name, numbers, harm) if any(harm.values()) else None


class _folder:
    """A folder that is gone afterwards. Nothing depends on that, so a file that Windows still holds stops nothing."""

    def __init__(self, inside):
        files.make_folder(inside, files.RESULTS)
        self.path = Path(tempfile.mkdtemp(prefix="test-", dir=inside))

    def __enter__(self):
        return self.path / "data"

    def __exit__(self, *_):
        files.clean_up(self.path)
