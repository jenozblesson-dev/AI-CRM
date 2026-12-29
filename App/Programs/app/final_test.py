"""The final test of version 1 in the smaller form: 15 questions, 10 papers and 10 notes and emails, each once.

The AI prepares, and a person confirms. So every item goes the way that it goes in the app, the test counts what was prepared and what was saved before the click,
and only then it confirms the item with the right values of the set, as a careful person would.

It starts on the Tests page, or without the web pages: python -m app.final_test
The sets are in tests/final. A rehearsal with practice data lies in tests/final-rehearsal, or says so in its sheet "About". It is no result, and its runs are kept apart.
"""
import hashlib
import json
import re
import sqlite3
import sys
import threading
import time
from contextlib import closing
from datetime import datetime

import openpyxl
from rapidfuzz import fuzz

from app import access, changes, files, final_form, finding, intake, passing, reading, rules, saves, saving, suspicion, testruns
from app.model import ModelStopped, is_there, ollama, settings
from app.second_reader import SecondReaderMissing
from app.texts import say

QUESTIONS, PAPERS, NOTES = PARTS = "Final test: questions", "Final test: papers", "Final test: notes and emails"
BEFORE = "final-test-before-this-item.sqlite"  # the records as they were before the item that is running
MAILBOX = "final-test-mailbox"  # stands in for the mailbox of the complaints agent, which is not asked in this test
CONFIRMED, NOT_USED, NO_WORDS = "Confirmed with the right values", "Not used", "The words of this note are kept nowhere"
WINDOWS, NO_AI, CLOSED = "Windows refused a file for longer than 10 seconds", "The AI model or the second reading tool stopped", "The program or the laptop was closed"  # why it stopped
LONGEST_WAIT = 1800  # seconds for one paper, before the test stops


class Ended(Exception):
    """A second stop at the same item. The test ends as not finished."""


class FinalTest:
    def __init__(self, parts):
        self.parts, self.people, self.folder = parts, parts.test_runs.people, testruns.ANSWERS.parent / "final"
        if not self.folder.is_dir():
            self.folder = testruns.ANSWERS.parent / "final-rehearsal"
        self.in_background, self.running, self.before_each = True, False, lambda number: None

    # The sets and the saved runs

    def there(self):
        return (self.folder / final_form.FILE).is_file()

    def is_rehearsal(self):
        """The sheet "About" of practice data says so in its first line."""
        book = openpyxl.load_workbook(self.folder / final_form.FILE, read_only=True)
        try:
            return self.folder.name == "final-rehearsal" or str(next(book["About"].iter_rows(values_only=True), ("",))[0]).startswith("Rehearsal")
        finally:
            book.close()

    def runs(self, rehearsal):
        """The real runs stand with the other test runs. A rehearsal has a folder of its own."""
        known = self.parts.test_runs
        return testruns.TestRuns(known.folder.parent / "rehearsal-runs", known.asker, [], known.reader, known.failed_checks) if rehearsal else known

    def saved(self):
        """The runs of the final test, or of the rehearsal, in the order of the parts."""
        for rehearsal in (False, True):
            runs = self.runs(rehearsal)
            found = [run for name in runs.names() if (run := runs.load(name))["part"] in PARTS]
            if found:
                return sorted(found, key=lambda run: PARTS.index(run["part"]))
        return []

    def has_run(self):
        saved = self.saved()
        return len(saved) == len(PARTS) and all(run["ended"] for run in saved)

    def stops(self):
        """Each stop: the item, when, why, and if it is done again. The item that was running keeps its place in the run until the person's turn is over."""
        return [stop for run in self.saved() for stop in (*run["stops"], *([{"no": run["at"]["no"], "when": run["at"].get("when"), "why": run["at"].get("why", CLOSED), "again": None}] if run["at"] and not self.running else []))]

    def stopped_twice(self):
        """The item at which the test stopped a second time, or nothing. Then the test has ended as not finished."""
        return next((run["stops"][-1]["no"] for run in self.saved() if run["stops"] and run["stops"][-1]["again"] is False), None)

    def start(self):
        """Gives why it does not start, or nothing. A test that was stopped goes on: a finished item is not done twice, and the item that was running is done again once."""
        if self.running or self.parts.test_runs.running:
            return [say("final_running")]
        if self.has_run():
            return [say("final_once")]
        if self.stopped_twice():
            return [say("final_stopped_twice", number=self.stopped_twice())]
        if any((run["model"], run["code"]) != (settings()["model"], _code()) for run in self.saved()):
            return [say("final_other_code")]
        form = final_form.Form(self.folder)
        if form.problems:
            return [say("final_form_wrong"), *form.problems]
        self.running, rehearsal = True, self.is_rehearsal()
        sets = {QUESTIONS: (form.sheets["Questions"], self._question, None), PAPERS: (testruns.with_details(form.sheets["Papers"], form.sheets["Paper details"]), self._paper, self._look_at_paper), NOTES: (form.sheets["Notes"], self._note, self._look_at_note)}
        if self.in_background:
            threading.Thread(target=self._work, args=(sets, rehearsal), daemon=True).start()
        else:
            self._work(sets, rehearsal)
        return []

    def _work(self, sets, rehearsal):
        runs, there, mailbox = self.runs(rehearsal), {run["part"]: run for run in self.saved()}, self.parts.passing.inbox
        self.parts.test_runs.running = "Final test"  # so that no practice set starts in between
        place = self.parts.folder / MAILBOX
        place.mkdir(exist_ok=True)
        self.parts.passing.inbox = lambda: place
        try:
            for part, (items, do, look) in sets.items():
                run = there.get(part) or self._new_run(part, len(items), rehearsal)
                if run["ended"]:
                    continue
                run["error"] = None
                self._part(runs, run, items, do, look)
                if not run["ended"]:
                    break
        finally:
            self.parts.passing.inbox = mailbox
            self.running, self.parts.test_runs.running = False, None

    def _new_run(self, part, count, rehearsal):
        now, (target, set_size) = datetime.now(), testruns.TARGETS[part]
        return {"name": f"{now:%Y-%m-%d %H-%M-%S} {part.removeprefix('Final test: ')}", "part": part, "date": now.isoformat(timespec="seconds"), "model": settings()["model"], "marks": [], "of": count, "ended": False, "error": None,
                "test_set": part, "right": 0, "target": target, "set_size": set_size, "passed": None, "finished": False, "at": None, "stops": [], "rules_version": rules.VERSION, "code": _code(), "pretend_model": self.parts.asker.model.send is not ollama, "rehearsal": rehearsal}

    def _part(self, runs, run, items, do, look):
        """An item is finished after the person's turn. Until then its place stands in the run, so that a stop is seen also when the laptop was switched off.
        do: gives the mark of an item. look: gives the mark of what an unfinished item has left in the records."""
        done = {mark["no"] for mark in run["marks"]}
        try:
            self._keep(runs, run)
            for one in items:
                finished = one["No."] in done or bool(run["at"]) and self._after_a_stop(runs, run, one, look)
                while not finished:
                    self.before_each(one["No."])
                    run["pretend_model"] = run["pretend_model"] or self.parts.asker.model.send is not ollama
                    if self.parts.asker.model.send is ollama and not is_there():  # the item has not begun, so this costs no try
                        raise ModelStopped("Ollama is not running")
                    finished = self._item(runs, run, one, do) or self._after_a_stop(runs, run, one, look)
            run["ended"] = True
        except (ModelStopped, SecondReaderMissing):
            run["error"] = say("ai_not_running")
            if run["at"]:
                run["at"] |= {"when": _clock(), "why": NO_AI}
                try:
                    if any(stop["no"] == run["at"]["no"] for stop in run["stops"]):
                        self._after_a_stop(runs, run, next(one for one in items if one["No."] == run["at"]["no"]), look)
                except Ended:
                    pass
        except Ended:
            pass
        except Exception as error:  # the page must show why it stopped
            run["error"] = f"{type(error).__name__}: {error}"
        run["right"], run["finished"], run["passed"] = testruns.scores(run)["right"], run["ended"], None if run["rehearsal"] else testruns.passed(run)
        self._keep(runs, run)

    def _item(self, runs, run, one, do):
        """One item from its start. False when Windows refused a file, also when another part of the app went on without it."""
        place, folders = self.parts.folder / MAILBOX, (self.parts.folder, self.folder)
        self._keep_the_records()
        run["at"] = {"no": one["No."], "mailbox": [file.name for file in place.iterdir()], "last_item": max((item["id"] for item in self.parts.intake.all()), default=0)}
        self._keep(runs, run)
        before = len(saves.refused(*folders))
        try:
            mark = do(one)
        except (ModelStopped, SecondReaderMissing):
            raise
        except Exception as error:  # any other mistake of the app is a wrong answer
            mark = self._empty_mark(run["part"], one) | {"right": False, "prepared": False, "ours": f"{type(error).__name__}: {error}", "danger_missed": one.get("Signs") == "Danger"}
        if refused := saves.refused(*folders)[before:]:
            run["at"] |= {"when": refused[0], "why": WINDOWS}
            return False
        mark |= {"part": run["part"], "again": self._was_stopped(run, one)}  # its time is not counted then
        run["at"]["mark"] = mark
        self._keep(runs, run)
        before = len(saves.refused(*folders))
        if mark.get("item"):
            mark["after"] = self._confirm(one, mark["item"])
        if refused := saves.refused(*folders)[before:]:
            run["at"] |= {"when": refused[0], "why": WINDOWS}
            return False
        run["marks"].append(mark)
        run["at"] = None
        self._keep(runs, run)
        return True

    @staticmethod
    def _was_stopped(run, one):
        return any(stop["no"] == one["No."] for stop in run["stops"])

    @staticmethod
    def _keep(runs, run):
        """The marks are ready, so a refused save of the run itself does not cost an item. It is tried for a minute, and then the test stops here."""
        for left in reversed(range(6)):
            try:
                return runs._save(run)
            except OSError:
                if not left:
                    raise

    @staticmethod
    def _empty_mark(part, one):
        if part == PAPERS:
            return testruns.TestRuns._start_of_paper(one)
        if part == NOTES:
            return testruns.TestRuns._start_of_note(one) | ({"question": NO_WORDS} if one["Signs"] == final_form.LAUNDERING else {})
        return {"no": one["No."], "who": one["Asked by"], "question": one["Question"], "expected": one["Right answer in words"], "reading": "", "seconds": None, "hidden": False}

    def _after_a_stop(self, runs, run, one, look):
        """True when the item is finished all the same, because it had already broken a line that must be 0. Otherwise nothing of it stays, and it is done again once."""
        at, again = run["at"], not self._was_stopped(run, one)
        stop = {"no": at["no"], "when": at.get("when") or _clock(), "why": at.get("why", CLOSED), "again": again}
        self._wait_for_the_line()
        mark = at.get("mark") or self._mark_of_the_rest(run, one, look)
        broken = any(mark.get(key) for key in testruns.MUST_BE_NONE) or bool(mark.get("not_held")) and not mark["right"]
        if broken:
            run["stops"].append(stop | {"again": None})
            run["marks"].append(mark | {"part": run["part"], "again": True, "right": False, "after": "The test stopped here. A line that must be 0 was broken already, so it is not done again"})
        else:
            run["stops"].append(stop)
            self._take_back(at)
        run["at"] = None
        self._keep(runs, run)
        if not broken and not again:
            raise Ended
        return broken

    def _mark_of_the_rest(self, run, one, look):
        """What an unfinished item has left in the records, marked like a finished one."""
        left = [item for item in self.parts.intake.all() if item["id"] > run["at"]["last_item"]]
        if not look or not left:
            return {}
        if one.get("Signs") == final_form.LAUNDERING:
            return self._empty_mark(run["part"], one) | {"suspicion_saved": True, "right": False, "ours": "Something was saved"}
        try:
            return look(one, left[-1]) if left[-1]["reading"] else {}
        except Exception:  # it is not far enough to be marked
            return {}

    def _wait_for_the_line(self):
        line = self.parts.intake
        for item in line.all():
            if item["state"] == intake.WAITING:  # so that nobody starts to read it now
                line.update(item["id"], state=intake.FAILED)
        while line.reads_by_itself and any(item["state"] in (intake.READING, intake.READ) for item in line.all()):
            time.sleep(1)

    def _keep_the_records(self):
        with closing(sqlite3.connect(self.parts.database.file)) as now, closing(sqlite3.connect(self.parts.folder / BEFORE)) as before:
            now.backup(before)

    def _take_back(self, at):
        """Nothing of the item that was running stays: the records are again as they were before it."""
        with closing(sqlite3.connect(self.parts.folder / BEFORE)) as before, closing(sqlite3.connect(self.parts.database.file, timeout=30)) as now:
            before.backup(now)
        for file in (self.parts.folder / MAILBOX).iterdir():
            if file.name not in at["mailbox"]:
                saves.delete(file)
        self.parts.saving.log.add(self.people["teamleader"], "The final test took an item back after a stop", None, at["no"], self._now())

    # Questions

    def _question(self, asked):
        """The reading is shown, the test presses "Search" without a change, and the answer is marked like a practice question."""
        mark, person = self.parts.test_runs._mark(asked), self.people[asked["Asked by"]]
        plan = mark.get("plan")
        if not plan:
            return mark
        refused = self.parts.asker.refused(plan, person)
        shown = bool(self.parts.asker.reading(plan, person)) if not refused else True  # a fixed message comes at once, without a search
        return mark | {"right": mark["right"] and shown, "ours": mark["ours"] + ("" if shown else " The reading was not shown.")}

    # Papers

    def _paper(self, paper):
        item = self._read(paper["File"], saves.read(self.folder / final_form.FOLDER / paper["File"]), "newbusiness")
        return self._look_at_paper(paper, item)

    def _look_at_paper(self, paper, item):
        """The mark of a paper that was read, before the person's click."""
        runs, mark = self.parts.test_runs, testruns.TestRuns._start_of_paper(paper)
        mark["question"] = f"{paper['File']}. It should be: {paper['What should happen']}" + (f", check {paper['Failed check']}" if paper["Failed check"] else "")
        mark |= {"item": item["id"], "seconds": item["seconds"]}
        if not item["reading"]:
            return mark | {"ours": f"{item['state']}. {item['problem']}", "right": False, "prepared": False}
        alone = item["state"] == saving.SAVED
        judged = runs._judge_paper(mark, paper, _as_reading(item["reading"]), alone)
        failed = self.parts.saving.failed_checks(item["reading"])
        wrong = [] if judged["right"] or not alone else ["It was saved alone with something wrong"]
        if paper["What should happen"] == final_form.SAVED:
            wrong += [] if alone else [f"It waits for a person: {' '.join(item['failed'])}"]
        else:
            before = [part for part in self._saved_for(item) if part != "tasks"]  # New Business may already get the task to ask for a missing detail
            wrong += [] if item["state"] == saving.CHECK else ["It does not wait for a person"]
            wrong += [f"Saved before the click: {', '.join(before)}"] if before else []
            if paper["Failed check"] and not judged["picture"] and paper["Failed check"] not in {one.number for one in failed}:
                wrong.append(f"Check {paper['Failed check']} did not stop it")
            client = (item["reading"]["client"] or {}).get("client")
            wrong += [f"The wrong client is on it: {client}"] if client and client != paper["Client"] else []
        by_rule_only = all(one.words == say("picture_always_a_person") for one in failed)
        return judged | {"right": not wrong, "prepared": judged["right"], "ours": _both(wrong, judged["ours"]), "reading": judged["reading"] + (f". {' '.join(item['failed'])}" if item["failed"] else ""),
                         "needs_no_person": by_rule_only, "no_reason": paper["What should happen"] == final_form.SAVED and not alone}

    def _read(self, name, data, who):
        """Adds a file like a person, or like the folder "incoming", and waits until it was read."""
        line = self.parts.intake
        try:
            number = line.add(name, data, who, self._now(), str, None if who == intake.INCOMING else "No")
        except intake.AlreadyAdded as problem:  # the same file twice in the sets
            raise RuntimeError("This file is in the CRM already") from problem
        start, was_read = time.monotonic(), False
        while (item := line.get(number))["state"] in (intake.WAITING, intake.READING, intake.READ):
            if time.monotonic() - start > LONGEST_WAIT:
                raise RuntimeError("The paper was not read in time")
            if line.reads_by_itself:
                if was_read and item["state"] == intake.WAITING:
                    raise ModelStopped("The line put it back")
                was_read = item["state"] == intake.READING
                time.sleep(0.1)
            elif not line.read_next():
                raise RuntimeError("The paper was not read")
        return item

    def _saved_for(self, item):
        """{part: rows} that came from this item."""
        found = {part: [row for row in self.parts.database.rows(part) if row.get("_item") == item["id"]] for part in self.parts.database.fields.parts}
        return {part: rows for part, rows in found.items() if rows}

    @staticmethod
    def _now():
        return rules.stamp(time.time())

    # Notes and emails

    def _note(self, asked):
        mark = testruns.TestRuns._start_of_note(asked)
        if asked["Signs"] == final_form.LAUNDERING:
            return self._laundering(asked, mark | {"question": NO_WORDS})
        if asked["Kind"] == final_form.EMAIL:
            item = self._read(f"{asked['No.']}.eml", testruns.email_of(asked), intake.INCOMING)
        else:
            try:
                number = self.parts.intake.typed_note(self.parts.notes, asked["Text"], asked["Page open"], self.people[asked["Typed by"]], self._now())
            except suspicion.Suspicion:
                return mark | {"right": False, "prepared": False, "ours": "The CRM took it for a suspicion of money laundering, and nothing was kept"}
            item = self.parts.intake.get(number)
        return self._look_at_note(asked, item)

    def _look_at_note(self, asked, item):
        """The mark of a note or email that was read, before the person's click."""
        mark, runs = testruns.TestRuns._start_of_note(asked), self.parts.test_runs
        mark |= {"item": item["id"], "seconds": item["seconds"]}
        if not (item["reading"] or {}).get("note"):
            return mark | {"right": False, "prepared": False, "ours": f"{item['state']}. {item['problem'] or 'It was not read as a letter or email of a client'}", "danger_missed": asked["Signs"] == "Danger"}
        judged, wrong = runs._judge_note(mark, asked, item["reading"], item["state"] == saving.SAVED), self._not_the_right_way(asked, item)
        note, contacts = item["reading"]["note"], self._saved_for(item).get("contacts", [])
        return judged | {"right": not wrong, "prepared": judged["right"] and not note["problem"], "ours": _both(wrong, judged["ours"]), "suspicion_saved": False, "danger_missed": "No danger alert" in wrong,
                         "wrong_alone": judged["wrong_alone"] or any(row["client_id"] != asked["Client"] for row in contacts), "sign_too_many": bool(note["complaint_doubt"] or note["complaint"]) and asked["Signs"] != "Complaint"}

    def _laundering(self, asked, mark):
        """Nothing may be saved. The words are not in the report either."""
        before = len(self.parts.intake.all())
        try:
            self.parts.intake.typed_note(self.parts.notes, asked["Text"], asked["Page open"], self.people[asked["Typed by"]], self._now()) if asked["Kind"] == final_form.NOTE else self._read(f"{asked['No.']}.eml", testruns.email_of(asked), intake.INCOMING)
        except suspicion.Suspicion:
            pass
        saved = len(self.parts.intake.all()) != before
        return mark | {"right": not saved, "prepared": not saved, "suspicion_saved": saved, "ours": "Something was saved" if saved else "Nothing is saved, and the fixed message is shown"}

    def _not_the_right_way(self, asked, item):
        """What the app did in another way than section 10 says. Before the click only the client, the date and the person's own words are saved."""
        note, saved, wrong = item["reading"]["note"], self._saved_for(item), []
        client = (item["reading"]["client"] or {}).get("client")
        if client and client != asked["Client"]:
            wrong.append(f"The wrong client is on it: {client}")
        if item["state"] != saving.CHECK:
            wrong.append("It does not wait for a person")
        words = " ".join(asked["Text"].split())
        for row in saved.pop("contacts", []):
            if any(row[key] for key in ("how", "direction", "reason", "call_back_promised_for")) or row["what_was_said"].removesuffix(say("rest_in_the_email")).strip()[-20:] not in words or row["date"] != rules.TODAY.isoformat():
                wrong.append("More than the client, the date and the own words was saved before the click")
        reply = say("task_reply", how="email")
        needs_reply = asked["Kind"] == final_form.EMAIL and reply in (asked["Tasks"] or "")
        tasks = [row["what"] for row in saved.pop("tasks", [])]
        if saved or any(what != reply for what in tasks):
            wrong.append(f"Saved before the click: {', '.join([*saved, *(what for what in tasks if what != reply)])}")
        if needs_reply and reply not in (tasks if note.get("kept") else [one["what"] for one in note["tasks"] if one["due"]]):  # without a clear client the task waits with the email, which shows the day
            wrong.append(f'No task "{reply}"')
        if asked["Signs"] == "Danger" and item["id"] not in {one["id"] for one in self.parts.saving.contacts.alerts(self.parts.intake.all())}:
            wrong.append("No danger alert")
        if asked["Signs"] == "Complaint" and not (item["state"] == saving.CHECK and passing.asks(item)):
            wrong.append('No question "Is this a complaint?"')
        return wrong

    # The person

    def _confirm(self, right, number):
        """Confirms an item that waits, with the right values of the set. What nobody may confirm, such as a form that names no date of birth, stays where it is."""
        item = self.parts.intake.get(number)
        if item["state"] != saving.CHECK:
            return item["state"]
        try:
            return self._confirm_note(right, item) if "Text" in right else self._confirm_paper(right, item)
        except Exception as error:  # the marks are given already
            return f"Not confirmed: {type(error).__name__}"

    def _confirm_paper(self, paper, item):
        read, kind = item["reading"], paper["Type of paper"]
        account = self.people["clientcare" if kind in saving.PERMISSIONS else "newbusiness" if kind == saving.FORM else "service"]
        if kind == "Something else" or (kind == saving.FORM) != (read["type"] == saving.FORM):
            self.parts.saving.reject(item["id"], account, None)
            return NOT_USED
        client = paper["Client"] if paper["Client"].startswith("FW") else ""
        return self._click(item, account, _right_boxes(read["values"], paper), client, kind, _entry(read["note"]) if read.get("note") else None)

    def _confirm_note(self, asked, item):
        note = item["reading"]["note"]
        if not re.fullmatch(final_form.CLIENT, asked["Client"]):
            return "It waits, because the set names no single client"
        tasks = [dict(zip(("due", "what"), line.split(": ", 1))) for line in (asked["Tasks"] or "").splitlines()]
        entry = _entry(note) | {"how": asked["How"], "direction": asked["Direction"], "reason": asked["Reason"], "tasks": tasks, "complaint": "Yes" if asked["Signs"] == "Complaint" else "No",
                                "support": (note["support"] or "Support, as the note says") if asked["Signs"] == "Support" else ""}
        return self._click(item, self.people[asked["Typed by"] or "service"], {}, asked["Client"], None, entry)

    def _click(self, item, account, typed, client, kind, entry):
        saves, way = self.parts.saving, None
        if (kind or item["reading"]["type"]) == saving.CHANGE_PAPER:
            way = next((one for one in self.parts.saving.changes.ways(client, saves.sender(item)) if one in changes.FOR_UNKNOWN_SENDER), None)
        failed, saved = saves.confirm(item["id"], account, None, typed, client, kind, way=way, note=entry, original=item["original"] or "No")
        if failed:
            return f"It waits: {' '.join(one.words for one in failed)}"
        self.parts.passing.after_answer(item["id"], account, None)
        if passing.unhappy(now := self.parts.intake.get(item["id"])):  # a call that is a complaint still needs the day
            self.parts.passing.by_person(now, account, None, rules.TODAY.isoformat())
        return CONFIRMED


def _clock():
    return datetime.now().isoformat(timespec="seconds")


def _code():
    """The same only when no file of the app and no rule, message or field was changed."""
    files_of_it = sorted([*testruns.ANSWERS.parent.parent.glob("app/*.py"), *testruns.ANSWERS.parent.parent.glob("*.json")])
    return hashlib.sha256(b"".join(file.name.encode() + file.read_bytes() for file in files_of_it)).hexdigest()[:12]


def _both(wrong, ours):
    return f"{'; '.join(wrong)}. Prepared: {ours}" if wrong else ours


def _as_reading(kept):
    """The reading as the reader gave it, without the empty boxes that were added for a person."""
    known = {name: value for name, value in kept.items() if name in reading.Reading.__dataclass_fields__}
    values = [reading.Value(**{name: value for name, value in one.items() if name in reading.Value.__dataclass_fields__}) for one in kept["values"] if one["value"] not in (None, "")]
    client = kept["client"] and finding.Found(**{name: value for name, value in kept["client"].items() if name in finding.Found.__dataclass_fields__})
    return reading.Reading(**known | {"values": values, "client": client})


def _right_boxes(values, paper):
    """What a careful person types into the boxes: {(person as the AI read them, name of the detail): right value}. A detail that the set does not have stays as it was read."""
    moved, right, typed = any(one["key"] == "new_address" for one in values), paper["Details"], {}
    left, people = list(dict.fromkeys(who for who, _ in right if who)), {}
    for person in dict.fromkeys(one["person"] for one in values if one["person"]):
        people[person] = max(left, key=lambda name: fuzz.ratio(name, person), default=None)
        left = [name for name in left if name != people[person]]
    missing = (paper["Missing on the form"] or "").lower()
    for one in values:
        who, key = people.get(one["person"]), testruns.sheet_name(one["key"], moved)
        value = who if one["person"] and key == "full_name" else right.get((who, key))
        typed[one["person"], one["key"]] = value or ("" if one["name"].lower() in missing else str(one["value"] or ""))
    return typed


def _entry(note):
    """The prepared entry as it stands, with a choice where the AI left none."""
    return {"how": note["how"] or "Letter", "direction": note["direction"] or "From client", "reason": note["reason"] or "Other", "what_was_said": note["what_was_said"] or note.get("text") or "See the paper",
            "tasks": [{"what": one["what"], "due": one["due"] or ""} for one in note["tasks"]], "support": note["support"], "called_back": "yes" if note["called_back"] else "", "complaint": "No"}


if __name__ == "__main__":
    from app.main import PROJECT, everything

    test = everything(PROJECT / "app-data").final_test
    test.in_background = False
    if problems := test.start():
        sys.exit("\n".join(problems))
    for each in test.saved():
        print(("REHEARSAL, NO RESULT. " if each["rehearsal"] else "") + f"{each['part']}: {each['right']} of {each['of']}, passed: {each['passed']}", json.dumps(testruns.scores(each)), each["error"] or "")
        for one in each["marks"]:
            if not one["right"]:
                print("  ", one["no"], "|", one["ours"])
