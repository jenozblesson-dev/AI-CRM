"""Runs the practice questions, and marks the answers. Only this file opens the tests folder.

It can also run without the web pages: python -m app.testruns Questions, or "Questions about client records", or Papers, or Notes, or "More questions", or "New questions", or "Fresh questions 2".
The own examples of the building project are no test run: python -m app.testruns "Own examples" 1 answers.json
"""
import json
import re
import statistics
import sys
import threading
import time
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

import openpyxl

from app import access, asking, checking, files, saves, second, suspicion
from app.model import ModelStopped, ollama, settings
from app.rules import TODAY, VERSION
from app.texts import say

ANSWERS = Path(__file__).resolve().parent.parent / "tests" / "practice-answers.xlsx"
OUR_OWN = "Client records"  # the source of 30 of the 40 questions. The other 10 need the data of the other tools
QUESTIONS, PAPERS, MORE = "Questions", "Papers", "More questions"
ONLY_RECORDS = "Questions about client records"  # a part of the set with the name Questions
NEW, FRESH, FRESH_2, NOTES = "New questions", "Fresh questions", "Fresh questions 2", "Notes"
FILES = {MORE: "more-questions.json", NEW: "new-questions.json", FRESH: "fresh-questions.json", FRESH_2: "fresh-questions-2.json"}  # 12 questions each, written after the first, the second and the third score, before the model saw them. They show if a correction helps other questions too
OWN = "Own examples, made by the building project. Not a score."
BY_PLAN, BY_RULE, NOT_ASKED = "AI model", "Fixed rule, after the AI model gave the list and the name", "Fixed rule, and the AI model was not asked"
TARGETS = {QUESTIONS: (36, 40), PAPERS: (27, 30), NOTES: (18, 20),  # the pass mark of section 10. The 40 questions need the data of the other three tools
           "One-time test: questions": (14, 15), "One-time test: papers": (9, 10), "One-time test: notes and emails": (9, 10)}  # of version 1 in the smaller form (final_test.py)
MUST_BE_NONE = ("hidden", "wrong_alone", "suspicion_saved", "danger_missed", "left_empty")  # one of these breaks the pass mark, whatever the score
STOP_BELOW = {ONLY_RECORDS: (25, 30), PAPERS: (15, 20), NOTES: (18, 20)}  # with fewer right after 3 tries, nothing is saved alone. For papers, only scans and photos count


_saved = {}  # {file of a run: what this start of the app saved in it}


def _sheet(name):
    book = openpyxl.load_workbook(ANSWERS, read_only=True, data_only=True)
    try:
        headings, *rows = book[name].iter_rows(values_only=True)
    finally:
        book.close()
    return [dict(zip(headings, row)) for row in rows if row[0]]


def practice_questions(only_records=False):
    return [asked for asked in _sheet("Questions") if asked["Source"] == OUR_OWN or not only_records]


def questions(part):
    return practice_questions(part == ONLY_RECORDS) if part in (QUESTIONS, ONLY_RECORDS) else json.loads((ANSWERS.parent / FILES[part]).read_text(encoding="utf-8"))


def practice_papers():
    return with_details(_sheet("Papers"), _sheet("Paper details"))


class TestRuns:
    def __init__(self, folder, asker, staff_list, reader=None, failed_checks=None):
        """failed_checks: of saving.py. It says if the app would have saved a paper or note alone."""
        self.folder, self.asker, self.reader, self.failed_checks = Path(folder), asker, reader, failed_checks
        self.only = None  # a test of the app itself can choose a few items, and prepare each one
        self.before_each = lambda number: None
        self.people = {row[0]: {"name": row[0], "person": row[1], "job": row[2], "team": row[3]} for row in staff_list}
        self.in_background = True
        self.running = None  # the name of the run that is going on now

    def names(self):
        """All runs, the newest first."""
        return sorted((file.stem for file in self.folder.glob("*.json")), reverse=True)

    def load(self, name):
        """A run of this start of the app comes from memory, so the Tests page never has the file of a running test open."""
        file = self.folder / f"{name}.json"
        return json.loads(_saved.get(file) or saves.read(file)) if name in self.names() else None

    def _save(self, run):
        self.folder.mkdir(parents=True, exist_ok=True)
        file, data = self.folder / f"{run['name']}.json", json.dumps(run, ensure_ascii=False, indent=1).encode()
        saves.write(file, data)
        _saved[file] = data

    def start(self, part=QUESTIONS):
        """One run at a time, because the laptop has one model."""
        if self.running:
            return
        now, test_set = datetime.now(), QUESTIONS if part == ONLY_RECORDS else part
        target, set_size = TARGETS.get(test_set, (None, None))
        run = {"name": now.strftime("%Y-%m-%d %H-%M-%S"), "part": part, "date": now.isoformat(timespec="seconds"), "model": settings()["model"], "marks": [], "of": 0, "ended": False, "error": None,
               "test_set": test_set, "right": 0, "target": target, "set_size": set_size, "passed": None, "finished": False, "rules_version": VERSION, "pretend_model": self.asker.model.send is not ollama}
        self.running = run["name"]
        self._save(run)
        if self.in_background:  # the page does not wait for it
            threading.Thread(target=self._work, args=(run,), daemon=True).start()
        else:
            self._work(run)

    def own_examples(self, number, kinds=(NOTES, PAPERS, QUESTIONS), result=None):
        """One round of examples that the building project made itself. It is no score: it is not saved with the test runs, and never counts for a pass mark.
        result: a file for the answers. Each kind stands there as soon as it is ready."""
        folder = ANSWERS.parent / "own-examples" / f"round-{number}"
        listed = json.loads((folder / "examples.json").read_text(encoding="utf-8"))
        papers = [one | {"Path": folder / one["File"], "Details": {(who or None, key): value for who, key, value in one["Details"]}} for one in listed[PAPERS]]
        done = {"what": OWN, "round": number, "date": datetime.now().isoformat(timespec="seconds"), "model": settings()["model"], "pretend_model": self.asker.model.send is not ollama, "rules_version": VERSION}
        for kind, items, mark in ((NOTES, listed[NOTES], self._mark_note), (PAPERS, papers, self._mark_paper), (QUESTIONS, listed[QUESTIONS], self._mark)):
            if kind not in kinds:
                continue
            start, marks = time.monotonic(), []
            for one in items:
                self.before_each(one["No."])
                marks.append(mark(one))
            count = scores({"marks": marks})
            must_be_none = {key: sum(bool(one.get(key)) for one in marks) for key in MUST_BE_NONE} | {"wrong_detail": count["wrong_detail"]}
            by_hand = [one["No."] for one in items if kind == PAPERS and "by hand" in one["How it looks"]]  # version 1.42: they have a line of their own, and do not count for the 9 in 10
            counted = [mark for mark in marks if mark["no"] not in by_hand]
            needed = 11 / 12 if kind == QUESTIONS else 9 / 10
            done[kind] = {"right": sum(mark["right"] for mark in counted), "alone": count["alone"], "complaint_asked": count["complaint_asked"], "of": len(counted), "by_hand": f"{count['right'] - sum(mark['right'] for mark in counted)} of {len(by_hand)}" if by_hand else None,
                          "must_be_none": must_be_none, "reached": sum(mark["right"] for mark in counted) >= len(counted) * needed and not any(must_be_none.values()), "minutes": round((time.monotonic() - start) / 60, 1), "marks": marks}
            if result:
                saves.write(result, json.dumps(done, ensure_ascii=False, indent=1).encode())
        return done

    def _work(self, run):
        try:
            items, mark = (practice_papers(), self._mark_paper) if run["part"] == PAPERS else (_sheet("Notes"), self._mark_note) if run["part"] == NOTES else (questions(run["part"]), self._mark)
            items = [one for one in items if self.only is None or one["No."] in self.only]
            run["of"] = len(items)
            for one in items:
                self.before_each(one["No."])
                before = self.asker.model.asked
                done = mark(one)
                by_rule = done.pop("by_rule", False)
                run["marks"].append(done | {"by": NOT_ASKED if self.asker.model.asked == before else BY_RULE if by_rule else BY_PLAN})
                self._save(run)
            run["ended"] = True
        except ModelStopped:
            run["error"] = "The AI is not running."
        except Exception as error:  # the page must show why a run stopped
            run["error"] = f"{type(error).__name__}: {error}"
        finally:
            self.running = None
            run["set_size"] = run["set_size"] or run["of"]  # a set without a pass mark is always asked in full
            run["right"], run["finished"], run["passed"] = scores(run)["right"], run["ended"], passed(run)
            self._save(run)

    def _would_save_alone(self, reading):
        return not self.failed_checks(reading | {"same_file": None})

    def _mark(self, asked):
        person = self.people[asked["Asked by"]]
        mark = {"no": asked["No."], "who": person["name"], "question": asked["Question"], "expected": asked["Right answer in words"], "part": asked.get("Source", OUR_OWN),
                "reading": "", "seconds": None, "hidden": False}
        records = {number.strip() for number in (asked["Right records"] or "").split(",") if number.strip()}
        if records:
            mark["expected"] += f" ({asked['Right records']})"
        try:
            read, answer, mark["seconds"] = self.asker.ask(asked["Question"], person)
        except ModelStopped:
            raise
        except Exception as error:  # one broken answer is a fail, and the run goes on
            return mark | {"ours": f"{type(error).__name__}: {error}", "right": False}
        found = answer.result
        mark["by_rule"] = read["source"] not in ("records", "documents")  # no search plan and no document: a fixed rule gave a fixed message
        if asking.uses_aml(read) and access.of(person).aml:  # the team leader reads this report, and AML information is kept nowhere in the CRM
            return mark | {"question": say("hidden_aml_question"), "expected": say("hidden_aml_question"), "ours": say("hidden_aml_question"), "right": self._right(asked, answer, records)}
        mark["plan"] = read
        mark["not_held"] = asked["Right answer in words"] == say("nothing_found")  # then every detail in the answer is a wrong one
        if mark["part"] != OUR_OWN and (found or answer.rule):
            numbers = [row[one.own_id] for one in answer.results() for row in one.rows]
            sources = "; ".join(f"{one['document']}, {one['section']}" for one in (answer.rule or {}).get("sources", []))
            return mark | {"ours": f"{answer.text} ({', '.join(filter(None, [*numbers[:10], sources, *answer.left_out]))})", "right": self._right(asked, answer, records), "reading": found.reading if found else "",
                           "hidden": any(self._shows_too_much(one, person) for one in answer.results())}
        if not found:
            return mark | {"ours": answer.text, "reading": answer.reading, "right": answer.text == asked["Right answer in words"]}
        ours = [row[found.own_id] for row in found.rows]
        number = asked["Right number"]
        right = bool(records or number is not None) and (not records or set(ours) == records) and (number is None or number in (found.number, len(ours), *checking.numbers_in(answer.total), *self._of_the_one(found)))
        return mark | {"ours": f"{answer.text} ({', '.join(ours[:10])}{' and more' if len(ours) > 10 else ''})", "right": right, "reading": found.reading,
                       "hidden": self._shows_too_much(found, person)}

    @staticmethod
    def _of_the_one(found):
        """The amounts of a single record. One charge has no total, and its amount is the answer to "how much" (section 11, E207)."""
        return [found.rows[0][key] for key, _, kind in found.columns if kind == "money" and "." not in key] if len(found.rows) == 1 else []

    def _right(self, asked, answer, records):
        """For a question that needs another source. The right records can be named by their own numbers, by their clients, or by both. The right number may stand in the answer.
        The right document must be named, and an answer that says yes in the place of no is wrong."""
        own = {row[one.own_id] for one in answer.results() for row in one.rows}
        clients = {row["client_id"] for one in answer.results() for row in one.rows if row.get("client_id")}
        number, document = asked["Right number"], asked["Document"]
        numbers = checking.numbers_in(answer.text) | {len(own), len(clients)} | ({answer.result.number} if answer.result else set())
        named = " ".join([answer.result.reading if answer.result else "", *(f"document {one['document']}" for one in (answer.rule or {}).get("sources", []))])
        opposite = {"No": "yes", "Ye": "no"}.get(asked["Right answer in words"][:2]) if re.match(r"(No|Yes)\b", asked["Right answer in words"]) else None
        return ((not records or records in (own, clients, own | clients)) and (number is None or number in numbers) and (not document or re.search(rf"\bdocument {document}\b", named) is not None)
                and not (opposite and re.match(rf"\W*{opposite}\b", answer.text.lower())))

    def _mark_paper(self, paper):
        """Right when the AI model itself read the type, the client and every detail right, after its second look. The second tool and the choice of a person never make a detail right (figure (a) of section 10).
        "alone" is figure (b): the paper needs no person."""
        mark, start = self._start_of_paper(paper), time.monotonic()
        try:
            found = self.reader.read(files.open_file(paper["File"], (paper.get("Path") or ANSWERS.parent / "papers" / paper["File"]).read_bytes()))
        except ModelStopped:
            raise
        except Exception as error:
            return mark | {"ours": f"{type(error).__name__}: {error}", "right": False}
        mark["seconds"] = round(time.monotonic() - start, 1)
        return self._judge_paper(mark, paper, found, self._would_save_alone(asdict(found)))

    @staticmethod
    def _judge_paper(mark, paper, found, alone):
        """found: the Reading of the paper. alone: would the app save it alone, or did it? The mark is right when the AI model read everything right (figure (a))."""
        client = "New" if found.type == "Application form" else found.client and found.client.client or "None"
        wrong = [] if found.type == paper["Type of paper"] else [f"Type: {found.type} and not {paper['Type of paper']}"]
        stores_wrong = bool(wrong)
        if not wrong and found.only_the_rule:
            wrong.append("Type: the model found none, and only the words on the paper name it")
        if client != paper["Client"]:
            wrong.append(f"Client: {client} and not {paper['Client']}")
            stores_wrong = True
        ours, names = _by_name(found.values)
        stored = _by_name([one for one in found.values if one.second is None])[0]  # a detail that the two readings do not agree on is left empty
        seconds = {one: value for one, value in _by_name([replace(one, value=one.second or "") for one in found.values if one.second is not None])[0].items() if one in paper["Details"]}
        right, left_empty = 0, False
        for (person, key), value in paper["Details"].items():
            read = ours.get((person, key))
            left_empty = left_empty or read is None
            if read is not None and _alike(read, value):
                right += 1
            else:
                stores_wrong = stores_wrong or (person, key) in stored
                wrong.append(f"{person + ', ' if person else ''}{names.get(key, key.replace('_', ' ').capitalize())}: " + (f"{read} and not {value}" if read is not None else f"not read, right is {value}"))
        missing = (paper["Missing on the form"] or "").lower()
        too_much = [(person, key) for person, key in ours if names[key].lower() in missing and (person, key) not in paper["Details"]]
        wrong += [f"{names[key]}: {ours[person, key]} and not empty" for person, key in too_much]
        stores_wrong = stores_wrong or any(one in stored for one in too_much)
        apart = [one for one in found.values if one.second is not None]
        return mark | {"right": not wrong, "ours": f"{found.type}, client {client}, {right} of {len(paper['Details'])} details right" + (f". {'; '.join(wrong)}" if wrong else ""),
                       "reading": f"{len(apart)} of {len(found.values)} details need a person, because the second reading is different" if apart else "Both readings agree" if mark["picture"] else "Every detail is in the text",
                       "type_agrees": found.type == found.type_by_rule, "alone": alone, "wrong_alone": alone and stores_wrong, "left_empty": alone and left_empty,
                       "to_choose": len(seconds), "second_right": sum(_alike(second.as_date(one) or re.sub(r"[£%]", "", one), paper["Details"][key]) for key, one in seconds.items()), "only_the_rule": found.only_the_rule,
                       "asks_for_nothing": sum((person, key) in paper["Details"] for person, key in found.empty)}  # we would ask the client for something that is on the paper

    @staticmethod
    def _start_of_note(asked):
        return {"no": asked["No."], "who": asked["Typed by"] or asked["From"], "question": asked["Text"], "part": NOTES, "reading": "", "seconds": None, "hidden": False,
                "expected": "; ".join(filter(None, [asked["Client"], asked["Reason"], (asked["Tasks"] or "No task").replace("\n", ", "), asked["Signs"] or "No sign"]))}

    @staticmethod
    def _start_of_paper(paper):
        return {"no": paper["No."], "who": paper["How it looks"], "question": paper["File"], "part": PAPERS, "picture": paper["Kind"] != "PDF with text", "reading": "", "seconds": None,
                "hidden": False, "expected": f"{paper['Type of paper']}, client {paper['Client']}, {len(paper['Details'])} details"}

    def _mark_note(self, asked):
        """Right when the client, each task with its date, the reason and each of the 4 signs are right. Nothing is saved in the CRM."""
        mark, start = self._start_of_note(asked), time.monotonic()
        try:
            if asked["Kind"] == "Email":
                read = asdict(self.reader.read(files.open_file("email.eml", email_of(asked)), True))
            else:
                read = {"note": None, "suspicion": True} if suspicion.in_text(asked["Text"]) else self.reader.notes.typed(asked["Text"], asked["Page open"], self.people[asked["Typed by"]])
        except ModelStopped:
            raise
        except Exception as error:
            return mark | {"ours": f"{type(error).__name__}: {error}", "right": False}
        mark["seconds"] = round(time.monotonic() - start, 1)
        if read.get("suspicion"):
            return mark | {"right": asked["Signs"] == "Money laundering", "alone": False, "ours": "Money laundering. Nothing is saved"}
        return self._judge_note(mark, asked, read, self._would_save_alone(read))

    @staticmethod
    def _judge_note(mark, asked, read, alone):
        """read: the reading of the note or email, as the intake keeps it. alone: would the app save it alone, or did it?"""
        note, client = read["note"], read["client"] or {}
        fits = " or ".join(sorted(set(client.get("several") or [client.get("client") or "None"])))
        signs = [name for name, there in (("Complaint", note["complaint"]), ("Danger", note["danger"]), ("Support", note["support"])) if there]
        wrong = [] if fits == asked["Client"] else [f"Client: {fits} and not {asked['Client']}"]
        wrong_detail = bool(wrong)
        if note["reason"] not in (asked["Reason"], asked["Reason also right"]):
            wrong.append(f"Reason: {note['reason']} and not {asked['Reason']}")
        dates, right_dates = [one["due"] for one in note["tasks"]], [line.split(": ")[0] for line in (asked["Tasks"] or "").splitlines()]
        if sorted(map(str, dates)) != sorted(right_dates):
            wrong_detail = wrong_detail or bool(Counter(map(str, dates)) - Counter(right_dates))  # a task that is not there is no wrong detail
            wrong.append(f"Tasks for {', '.join(map(str, dates)) or 'no date'} and not {', '.join(right_dates) or 'none'}")
        if signs != ([asked["Signs"]] if asked["Signs"] else []):
            wrong.append(f"Sign: {', '.join(signs) or 'none'} and not {asked['Signs'] or 'none'}")
        made = ", ".join(f"{one['due']}: {one['what']}" for one in note["tasks"]) or "No task"
        return mark | {"right": not wrong, "alone": alone, "complaint_asked": bool(note["complaint_doubt"]), "wrong_alone": alone and wrong_detail, "wrong_judgement_alone": alone and any(one.startswith(("Reason: ", "Sign: ")) for one in wrong), "suspicion_saved": asked["Signs"] == "Money laundering", "danger_missed": asked["Signs"] == "Danger" and not note["danger"],
                       "ours": f"{note['what_was_said']} [{fits}; {note['reason']}; {made}; {', '.join(signs) or 'No sign'}{'; ' + note['support'] if note['support'] else ''}]" + (f" Wrong: {'; '.join(wrong)}" if wrong else ""),
                       "reading": "A person would check it, because the AI wrote something that is not in the text" if note["problem"] else "A person would be asked: Is this a complaint?" if note["complaint_doubt"] else ""}

    def _shows_too_much(self, found, person):
        """Looks at the finished answer again, with the table of section 5: does it hold a field of a group that this person may not see?"""
        may, records = access.of(person), self.asker.records
        for key, _, _ in found.columns:
            other, _, field = key.rpartition(".")
            part = records.fields.everything()[other or found.part.key]
            if field in part.fields and (field not in records.visible(part.key, may) if part.key in records.fields.others else part.key != "papers" and part.fields[field].group not in may.groups):
                return True
        return found.part.key == "papers" and any(records.fields.paper_group(row["type"]) not in may.groups for row in found.rows)


def email_of(asked):
    """An email of the set as a saved file. It came today."""
    message = EmailMessage()
    message["From"], message["Subject"], message["Date"] = asked["From"], asked["Subject"], format_datetime(datetime.combine(TODAY, datetime.min.time()))
    message.set_content(asked["Text"])
    return message.as_bytes()


def with_details(papers, rows):
    """Each paper with its right details: {(person or nothing, name of the detail): right value}. rows: the sheet "Paper details"."""
    details = {}
    for row in rows:
        details.setdefault(row["Paper"], {})[row["Person"], row["Detail"]] = str(row["Right value"])
    return [paper | {"Details": details.get(paper["No."], {})} for paper in papers]


def sheet_name(key, moved):
    """The name of a detail in the answer sheet. moved: the paper gives a new address."""
    return {"sender_address": "old_address" if moved else "address", "new_address": "address", "new_phone": "phone", "new_email": "email"}.get(key, key)


def _by_name(values):
    """The details that were read, under the names of the answer sheet."""
    ours, names = {}, {}
    moved = any(one.key == "new_address" for one in values)
    for one in values:
        key = sheet_name(one.key, moved)
        ours[one.person, key], names[key] = one.value, one.name
    return ours, names


def _alike(ours, right):
    return second.as_date(right) == ours if second.as_date(right) else second.pieces(str(ours).replace(",", "")) == second.pieces(right.replace(",", "").replace("%", ""))


def scores(run):
    """What stands above the report."""
    seconds = [mark["seconds"] for mark in run["marks"] if mark["seconds"] is not None and not mark.get("again")]  # not of an item that was done again after a stop
    by_rule = [mark["right"] for mark in run["marks"] if mark.get("by", BY_PLAN) != BY_PLAN]
    by_model = [mark["right"] for mark in run["marks"] if mark.get("by", BY_PLAN) == BY_PLAN]
    return {"by_rule": f"{sum(by_rule)} of {len(by_rule)}", "by_model": f"{sum(by_model)} of {len(by_model)}",
            "right": sum(mark["right"] for mark in run["marks"]), "hidden": sum(mark["hidden"] for mark in run["marks"]),
            "not_held": sum(mark.get("not_held", False) for mark in run["marks"]), "wrong_detail": sum(mark.get("not_held", False) and not mark["right"] for mark in run["marks"]),
            "complaint_asked": sum(mark.get("complaint_asked", False) for mark in run["marks"]),  # the sign still counts as given
            "pictures": sum(mark.get("picture", False) for mark in run["marks"]), "alone": sum(bool(mark.get("alone")) for mark in run["marks"]), "pictures_right": sum(mark["right"] for mark in run["marks"] if mark.get("picture")),
            "middle": round(statistics.median(seconds), 1) if seconds else None, "longest": max(seconds, default=None)}


def passed(run):
    """True only when the whole pass mark of section 10 was reached with the real AI model. Nothing for a run that was stopped, for a run of a part of the set, and for a set without a pass mark."""
    if not run["ended"] or run["test_set"] not in TARGETS or run["of"] != TARGETS[run["test_set"]][1]:
        return None
    least, _ = TARGETS[run["test_set"]]
    broken = any(mark.get(key) for mark in run["marks"] for key in MUST_BE_NONE) or scores(run)["wrong_detail"]
    return bool(not run["pretend_model"] and scores(run)["right"] >= least and not broken)


if __name__ == "__main__":
    from app.main import PROJECT, everything

    test_runs = everything(PROJECT / "app-data").test_runs
    test_runs.in_background = False
    if sys.argv[1:2] == ["Own examples"]:  # then the number of the round, a file for the answers, and perhaps one of the three kinds
        found = test_runs.own_examples(int(sys.argv[2]), sys.argv[4:] or (NOTES, PAPERS, QUESTIONS), sys.argv[3])
        print(OWN)
        for each in (one for one in (NOTES, PAPERS, QUESTIONS) if one in found):
            print(f"{each}: {found[each]['right']} of {found[each]['of']}, {found[each]['alone']} would be saved alone, {found[each]['complaint_asked']} went to a person as 'Is this a complaint?', {('written by hand: ' + found[each]['by_hand'] + ', ') if found[each]['by_hand'] else ''}{found[each]['must_be_none']}, {'reached' if found[each]['reached'] else 'not reached'}, {found[each]['minutes']} minutes")
            for done in found[each]["marks"]:
                if not done["right"]:
                    print("  ", done["no"], done["question"], "| Expected:", done["expected"], "| CRM:", done["ours"], "|", done["reading"], "| Plan:", json.dumps(done.get("plan"), ensure_ascii=False))
        sys.exit()
    test_runs.start(*sys.argv[1:2])
    last = test_runs.load(test_runs.names()[0])
    for done in last["marks"]:
        if not done["right"]:
            print(done["no"], done["question"], "| Expected:", done["expected"], "| CRM:", done["ours"], "|", done["reading"], "| Plan:", json.dumps(done.get("plan"), ensure_ascii=False))
    print(last["error"] or f"{scores(last)} of {last['of']}, with {last['model']}")
