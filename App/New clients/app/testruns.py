"""Runs the practice set on a test copy, and marks what the tool did.

It also runs without the web pages: python -m app.testruns forms, or prepared, fixed or checks, or the numbers of a few items, such as PA-01 R12.
The one-time test starts only there: python -m app.testruns final. It runs once, and "check-final" looks only at the form of the files. If it stopped, the same command goes on with the item that stopped. After a second stop at the same item it does not go on.
A run that stopped, that read only some items or that used a pretend model never says "passed".
"""
import hashlib
import json
import logging
import shutil
import statistics
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from app import answers, fields, files, fixedchecks, fixedparts, form, model, reading, replies, rules, sets, settings, texts
from app.sets import AFTER, APPLICATIONS, F_AFTER, F_APPLICATIONS, F_FORMS, F_PREPARED, FORMS, PREPARED, SCANS, add_all, practice_forms, practice_replies, read_right  # noqa: F401  the last three also for the test copy

PROJECT = Path(__file__).resolve().parent.parent
CHECKS = "The fixed checks, without what waits for another tool"
FINAL, CHECK_FINAL = "final", "check-final"
NO_FINAL_SET = "The one-time set is not here. It is not part of this copy."
CHOICES = {"forms": (FORMS, SCANS), "prepared": (PREPARED,), "fixed": (APPLICATIONS, AFTER), "checks": (CHECKS,), FINAL: (F_FORMS, F_PREPARED, F_APPLICATIONS, F_AFTER, CHECKS)}
ITEMS = {FORMS: 26, SCANS: 6, PREPARED: 6, APPLICATIONS: 26, AFTER: 20, F_FORMS: 10, F_PREPARED: None, F_APPLICATIONS: 10, F_AFTER: 10, CHECKS: len(fixedchecks.tested_here())}  # None: as many as the one-time set has
TARGETS = {FORMS: 24, F_FORMS: 9} | {name: ITEMS[name] for name in (APPLICATIONS, AFTER, F_APPLICATIONS, F_AFTER, CHECKS)}  # the scans of the CRM have no pass mark of their own, but one of their values used wrongly fails the forms
READ_BY_THE_AI = FORMS, SCANS, F_FORMS
TO_READ = PREPARED, F_PREPARED  # a person reads them
NO_MODEL = "None, only fixed rules"
CHANGED = ", with changes that are not in the repository"
STOP_BELOW = 20  # of the 26 forms
NO_MODEL_THERE = "Ollama does not answer. Start it, and then start the same command again. For a run on the Tests page, start a new run."
SECOND_STOP = "The run stopped twice at the same item, so it is not finished, and it does not go on."
RESULTS_HELD = "The file of the results could not be saved, because another program holds it. Start the same command again."
MODEL_STOPPED, PROGRAM_ENDED = "the AI model stopped", "the program, or the laptop, stopped"
THE_PROGRAM = "app", "code-tests", "rules.json", "texts.json", "fields.json"
RIGHT, PERSON, WRONG = "Right", "A person looks", "Wrong"


def version():
    """The commit in the repository that this copy was made from. A copy without the repository has it in copy.json, beside the folder of the tool."""
    file = PROJECT.parent / "copy.json"
    if file.exists():
        return json.loads(file.read_text(encoding="utf-8"))["version"]
    asked = [subprocess.run(["git", *words], cwd=PROJECT, capture_output=True, text=True) for words in (("rev-parse", "--short", "HEAD"), ("status", "--porcelain", "."))] if shutil.which("git") else []
    if not asked or any(one.returncode for one in asked):
        return None
    return asked[0].stdout.strip() + (CHANGED if asked[1].stdout.strip() else "")


def fingerprint():
    """The same as long as no file of the program, the rules and the texts changes."""
    whole = hashlib.sha256()
    for name in THE_PROGRAM:
        for file in sorted((PROJECT / name).rglob("*")) if (PROJECT / name).is_dir() else [PROJECT / name]:
            if file.is_file() and "__pycache__" not in file.parts:
                whole.update(file.relative_to(PROJECT).as_posix().encode() + file.read_bytes())
    return whole.hexdigest()


def to_prepare(emails):
    """The emails for which the AI model prepares something, or the fixed words about advice go out. A person ticked the kinds."""
    return [one for one in emails if {replies.QUESTION, replies.BEST, replies.CHANGE} & set(one["kinds"])]


def prepare(one, ask):
    """What the tool prepares after a person ticked the right kinds. A person reads it. It has no pass mark."""
    began = time.monotonic()
    to_read = [{"kind": kind, "expected": one["right"][kind], "ours": ours, "why": why} for kind, ours, why in _prepared(one, ask)]
    return {"no": one["no"], "set": one["set"], "scan": False, "parts": [], "text": one["text"], "to_read": to_read, "seconds": round(time.monotonic() - began, 1)}


def _prepared(one, ask):
    """(kind, what was prepared, why something was not). The same steps as for a real email, and in the same order."""
    if replies.QUESTION in one["kinds"]:
        draft, why = answers.from_documents(one["record"], one["needed"], one["text"], one["day"], ask)
        yield replies.QUESTION, _words_of(draft) if draft else "No answer was prepared", why
    if replies.BEST in one["kinds"]:
        yield replies.BEST, _words_of(answers.no_advice(one["day"], one["record"])), ""
    if replies.CHANGE in one["kinds"]:
        names = {who["person_id"]: who["full_name"] for who in one["record"]["people"]}
        found, reasons = replies.read_changes(one["text"], one["record"], one["details"], ask)
        lines = [f"{change.detail}{', ' + names[change.person_id] if change.person_id else ''}: {change.value}" if change.detail else "A new detail that only a person can say. New Business reads the email" for change in found]
        yield replies.CHANGE, "\n".join(lines) or texts.write("reply_no_new_detail", one["day"]), "\n".join(reasons)


def _words_of(draft):
    return f"{draft.words}\n\nFrom: {draft.source}"


def mark(one, ask):
    """What the tool would use, beside the right values. A National Insurance number is never written into a report."""
    began = time.monotonic()
    try:
        read = reading.read_form(one["file"], one["client"], ask)
    except form.NotTheForm:
        read = reading.Read(dict.fromkeys(one["right"]), orders=["The form was not recognised"])
    to_person = {difference.key: difference for difference in read.differences}
    names, parts = {f.key: f.name for f in fields.load().parts["form_details"].fields.values()}, []
    for key, right in one["right"].items():
        ours = read.details[key]
        state = PERSON if key in to_person or read.orders else RIGHT if form.same_words(str(ours), str(right)) else WRONG
        if key in reading.PRIVATE:
            expected, got = ("A number" if right else None), ("The same number" if state == RIGHT and right else "Another number" if ours else None)
        else:
            expected, got = reading.shown(key, right), reading.shown(key, ours)
        if state == PERSON:
            seen = to_person.get(key)
            both = [None if words is None else "a number" if key in reading.PRIVATE else words for words in (seen.by_model, seen.by_second)] if seen else []
            got = f"AI model: {both[0] or 'nothing found'}. Second tool: {both[1] or 'nothing found'}" if seen else "; ".join(read.orders)
        parts.append({"name": names[key], "expected": expected, "ours": got, "state": state})
    return {"no": one["no"], "set": one["set"], "scan": bool(read.paper and read.paper.is_picture), "parts": parts, "seconds": round(time.monotonic() - began, 1)}


def results(run):
    """One line for each set that this run opened. "of" counts the items that were really read. "passed" is empty until the whole set was read,
    and True only when the whole pass mark was reached in a finished run with the real model, with each line that must be 0 at 0.
    "right" is empty for what only a person can judge."""
    found = []
    for name, size in ITEMS.items():
        marks = [one for one in run["marks"] if one["set"] == name]
        if marks:
            found.append(_result(run, name, max(size, len(marks)) if name == CHECKS else size or run["to_prepare"], marks))
    return found


def _result(run, name, size, marks):
    model_used, target = name in READ_BY_THE_AI + TO_READ, size if name == CHECKS else TARGETS.get(name)
    whole, pretend = run["ended"] and len(marks) == size, run["pretend"] and model_used
    right = None if name in TO_READ else sum(is_right(one) for one in marks)
    from_scans = _count(WRONG, [one for one in run["marks"] if one["scan"]]) if name in READ_BY_THE_AI else None
    broken = [what for one in marks for what in one.get("broken", ())]
    if target is None or run.get("not_finished") or len(marks) < size or name == FORMS and not from_scans and not _all_scans(run):
        passed = None
    else:
        reached = right >= target and not from_scans and not broken and not pretend
        passed = None if reached and not run["ended"] else reached  # what is missed stays missed, and nothing passes before the end
    more = {}
    if name in (FORMS, F_FORMS):
        for kind, scan in (("with_text", False), ("scans", True)):
            of_this_kind = [is_right(one) for one in marks if one["scan"] == scan]
            more[kind] = [sum(of_this_kind), len(of_this_kind)]
    if name in (APPLICATIONS, F_APPLICATIONS):
        alone = [one["nobody"] for one in marks if one["nobody"] is not None]
        more |= {"nobody": [sum(alone), len(alone)], "read": sum(one["read"] for one in marks)}
    if name in (APPLICATIONS, AFTER, F_APPLICATIONS, F_AFTER):
        more["broken"] = {what: broken.count(what) for what in fixedparts.MUST_BE_0}
    if model_used:
        more |= _times(marks)
    return {"set": name, "set_size": size, "right": right, "of": len(marks), "target": target, "passed": passed, "model": run["model"] if model_used else NO_MODEL, "rules_version": run["rules_version"], "date": run["date"],
            "pretend": pretend, "finished": whole, "to_person": _count(PERSON, marks), "wrong": _count(WRONG, marks), "wrong_from_scans": from_scans} | more


def _all_scans(run):
    return run["ended"] and sum(one["set"] == SCANS for one in run["marks"]) == ITEMS[SCANS]


def _count(state, marks):
    return sum(part["state"] == state for one in marks for part in one["parts"])


def _times(marks):
    seconds = [one["seconds"] for one in marks]
    return {"middle": round(statistics.median(seconds), 1), "longest": max(seconds)}


def is_right(one):
    return all(part["state"] == RIGHT for part in one["parts"])


@dataclass(frozen=True)
class Item:
    """What is done again from its start when it stopped: one form, one reply for the prepared answers, all applications together, one reply for the next step, or all code tests together."""
    set: str
    no: str  # empty when the item is the whole set
    work: Callable  # gives its marks
    failed: Callable  # (words) its marks when an error in the program ended it


def has_a_result(run, name, no):
    return any(one["set"] == name and no in ("", one["no"]) for one in run["marks"])


class TestRuns:
    """One file for each run, saved after each form, so that a stopped run is not lost."""

    def __init__(self, folder, ask=model.ask, make=None):
        self.folder, self.ask, self.make = Path(folder), ask, make  # make(folder): the whole app with its data in this folder
        self.only = None  # the numbers of a few items, for a first try
        self.in_background = True
        self.running = None
        self.run_checks, self.final_set, self.version = fixedchecks.run, sets.FINAL, version
        self.is_there = model.is_there
        self.rehearsal = False  # code-tests/rehearsal.py runs the final program with practice files, in a folder of its own

    def names(self):
        """All runs, the newest first."""
        return sorted((file.stem for file in self.folder.glob("*.json")), reverse=True)

    def load(self, name):
        return json.loads(files.read_text(self.folder / f"{name}.json", files.RESULTS)) if name in self.names() else None

    def final_run(self):
        """The one one-time test, or None."""
        return next((run for run in map(self.load, self.names()) if run.get("final")), None)

    def start(self, what=None):
        """what: one of CHOICES, or None for the whole practice set. One run at a time, because the laptop has one model."""
        if self.running:
            return
        now = datetime.now().astimezone()  # the real date, never the clock of the test copy
        chosen = CHOICES.get(what) or (FORMS, SCANS, PREPARED) + (() if self.only else (APPLICATIONS, AFTER, CHECKS))
        run = {"name": now.strftime("%Y-%m-%d %H-%M-%S"), "date": now.isoformat(timespec="seconds"), "model": settings.load()["model"], "rules_version": rules.version(),
               "pretend": self.ask is not model.ask, "chosen": chosen, "final": what == FINAL, "rehearsal": self.rehearsal, "version": self.version(), "program": fingerprint(), "begun": None, "stops": [], "not_finished": False, "sets": [], "marks": [], "ended": False, "error": None}
        if what == FINAL:
            run = self._the_final_one(run)
        self.running = run["name"]
        if self.in_background:
            threading.Thread(target=self._work, args=[run], daemon=True).start()
        else:
            self._work(run)

    def _the_final_one(self, new):
        """The hidden set is used once. A one-time test that stopped goes on where it was, with the same model and rules."""
        if not self.final_set.is_there:
            raise ValueError(NO_FINAL_SET)
        problems = sets.problems_of(self.final_set, ITEMS[F_APPLICATIONS], ITEMS[F_AFTER])
        if problems:
            raise ValueError("The one-time set does not have the right form, so nothing was run. " + ". ".join(problems))
        if not self.rehearsal and (not new["version"] or new["version"].endswith(CHANGED)):
            raise ValueError("The one-time test needs a copy of one version in the repository, without a change.")
        begun = self.final_run()
        if begun and begun["ended"]:
            raise ValueError(f"The one-time test was already run: {begun['name']}. It runs only once.")
        if begun and begun["not_finished"]:
            raise ValueError(SECOND_STOP)
        if begun and any(begun[key] != new[key] for key in ("model", "rules_version", "pretend", "version", "program")):
            raise ValueError("The one-time test began with another AI model, other rules or another version of the tool. It can only go on with the same ones.")
        return begun or new

    def _work(self, run):
        place = self.final_set if run["final"] else sets.PRACTICE
        try:
            run["error"] = None
            items = self._items(run, place)
            self._look_at_the_begun_one(run, place, items)
            for item in items:
                if run["not_finished"]:
                    break
                if not has_a_result(run, item.set, item.no):
                    self._do(run, place, item)
            run["ended"] = not run["not_finished"]
            run["error"] = SECOND_STOP if run["not_finished"] else None
        except model.ModelStopped:
            run["error"] = SECOND_STOP if run["not_finished"] else NO_MODEL_THERE
        except Exception as error:  # outside of an item, so no item lost its try
            _log("A test run stopped", error)
            run["error"] = type(error).__name__ if run["final"] else f"{type(error).__name__}: {error}"
        finally:
            self._save_at_the_end(run)
            self.running = None

    def _items(self, run, place):
        """What this run does, in its order. No file of an item is opened here."""
        forms, letters, folder = practice_forms(place), practice_replies(place), self.folder / "copies"
        run["to_prepare"] = len(to_prepare(letters))
        found = [Item(one["set"], one["no"], lambda one=one: [(prepare if one["set"] in TO_READ else mark)(one, self.ask)], lambda why, one=one: [_failed(one, why)]) for one in forms + to_prepare(letters)]
        found.append(Item(place.applications, "", lambda: fixedparts.applications(folder, self.make, place), lambda why: [_failed({"set": place.applications, "no": row["No."]}, why, nobody=None, read=False) for row in place.sheet("Applications")]))
        found += [Item(place.after, one["no"], lambda one=one: [fixedparts.after_the_reply(folder, self.make, one, place)], lambda why, one=one: [_failed({"set": place.after, "no": one["no"]}, why)]) for one in letters]
        found.append(Item(CHECKS, "", lambda: self._checks(run), lambda why: fixedchecks.none_ran(CHECKS, why)))
        return [one for one in found if one.set in run["chosen"] and not (self.only and one.no and one.no not in self.only)]

    def _checks(self, run):
        return fixedchecks.marks(self.run_checks(), CHECKS)

    # One item, and what stops it

    def _do(self, run, place, item):
        """Once, and once more from its start when a file was refused."""
        while not run["not_finished"]:
            if item.set in READ_BY_THE_AI + TO_READ and not run["pretend"] and not self.is_there():
                raise model.ModelStopped  # before the item began, so it did not lose a try
            began, marks = datetime.now().astimezone().isoformat(timespec="seconds"), []
            with files.watch(self.folder, place.folder, place.registers.parent) as refused:
                try:
                    run["begun"] = {"set": item.set, "no": item.no, "when": began}
                    self._save(run)
                    marks = item.work()
                except model.ModelStopped:
                    self._stopped(run, item, began, MODEL_STOPPED)
                    raise
                except Exception as error:
                    marks = [] if refused else item.failed(type(error).__name__)
                    if not refused:
                        _log("An item of a test run failed", error)
                if not refused:
                    run["marks"] += marks
                    run["begun"] = None
                    try:
                        return self._save(run)
                    except files.Held:
                        run["marks"] = run["marks"][:-len(marks)] if marks else run["marks"]
            if self._stopped(run, item, refused[0]["when"], f"Windows refused {refused[0]['kind']} for {files.LONGEST} seconds", marks):
                return None
        return None

    def _look_at_the_begun_one(self, run, place, items):
        """An item that began and has no result: the program was ended in the middle of it."""
        begun = run["begun"]
        if begun:
            item = next(one for one in items if (one.set, one.no) == (begun["set"], begun["no"]))
            marks = fixedparts.after_an_end(self.folder / "copies", self.make, place, item.set, item.no) if item.set in (place.applications, place.after) else []
            self._stopped(run, item, begun["when"], PROGRAM_ENDED, marks)

    def _stopped(self, run, item, when, why, marks=()):
        """True when this item gets no other try, because a line that must be 0 was already broken. marks: what is known of it. A second stop ends the run."""
        broken = any(one.get("broken") or one["scan"] and one["set"] in READ_BY_THE_AI and _count(WRONG, [one]) or item.set == CHECKS and one["no"] in fixedchecks.ABOUT_AML and not is_right(one) for one in marks)
        before = any((one["set"], one["no"]) == (item.set, item.no) for one in run["stops"])
        run["stops"].append({"set": item.set, "no": item.no, "when": when, "why": why, "again": not broken and not before, "broken": broken})
        run["marks"] += marks if broken else []
        run["begun"], run["not_finished"] = None, before and not broken
        return broken

    def _save(self, run):
        run["sets"] = results(run)
        files.make_folder(self.folder, files.RESULTS)
        files.save(self.folder / f"{run['name']}.json", json.dumps(run, ensure_ascii=False, indent=1), files.RESULTS)

    def _save_at_the_end(self, run):
        """When this is refused too, the file still says which item began, so nothing is done too often."""
        try:
            self._save(run)
        except files.Held:
            logging.warning(RESULTS_HELD)


def _log(what, error):
    """Where it happened. The words of the error stay out, because they can hold something from the one-time set."""
    logging.error("%s: %s\n%s", what, type(error).__name__, "".join(traceback.format_tb(error.__traceback__)))


def _failed(one, why, **more):
    """An error in the program is never a stop. The item is "Fail", and is not done again."""
    return {"no": one["no"], "set": one["set"], "scan": False, "parts": [{"name": "No error in the program", "expected": "None", "ours": why, "state": WRONG}], "broken": [], "seconds": 0} | more


def command(asked, runs):
    """From the command line. Gives what stands on the screen at the end, without a word from an item of the one-time set."""
    runs.in_background, runs.only = False, [one for one in asked if one not in CHOICES] or None
    if asked == [CHECK_FINAL]:
        if not runs.final_set.is_there:
            raise ValueError(NO_FINAL_SET)
        return "\n".join(sets.problems_of(runs.final_set, ITEMS[F_APPLICATIONS], ITEMS[F_AFTER])) or "The one-time set has the right form. Nothing was run."
    what = asked[0] if asked and asked[0] in CHOICES else None
    if what == FINAL and len(asked) > 1:
        raise ValueError("The one-time test runs with its whole set.")
    runs.start(what)
    ended = runs.final_run() if what == FINAL else runs.load(runs.names()[0])
    lines = []
    for one in ended["marks"] if what != FINAL else ():
        lines += [f"{one['no']} {[part for part in one['parts'] if part['state'] != RIGHT]}"] if not is_right(one) else []
        lines += [f"{one['no']} for a person to read: {part}" for part in one.get("to_read", ())]
    return "\n".join([*lines, f"{'Ended' if ended['ended'] else ended['error'] or RESULTS_HELD} {json.dumps(ended['sets'], indent=1)}"])


if __name__ == "__main__":
    from app import main  # only here, because the app itself opens this file

    try:
        print(command(sys.argv[1:], TestRuns(PROJECT / "app-data" / "test-runs", make=main.everything)))
    except ValueError as why:
        sys.exit(str(why))
