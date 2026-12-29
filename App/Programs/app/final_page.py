"""The report of the final test on the Tests page: the fixed first lines, the marks, the lines that must be 0, the figures without a mark, and what is not tested yet."""
import statistics
from datetime import datetime
from html import escape

from app import testruns
from app.final_test import NOTES, PAPERS, PARTS, QUESTIONS
from app.pages import day, facts, message, table
from app.texts import say

NAMES = {QUESTIONS: "questions", PAPERS: "papers", NOTES: "notes and emails"}
RIGHT = {QUESTIONS: "The right records and the right number", PAPERS: "Handled the right way", NOTES: "Handled the right way"}
NOT_TESTED = (("The 5 final questions that need the company assistant, the AML agent or the complaints agent", "The final tests of these three tools"),
              ("ASK-09 to ASK-13, ASK-17 to ASK-20, ACC-05 and ACC-06 with real data", "The same"),
              ("Fixed checks F25 and F30 with the real tools", "The same"),
              ('Later changes', "Their own plans"))


def start(test):
    """The button, only in a copy where the sets are."""
    if not test.there() or test.has_run() or test.stopped_twice() or test.running or test.parts.test_runs.running:
        return ""
    return f'<form method="post" action="/tests/final"><button>Start the final test</button></form>\n<p>{"Practice data in the same form: a rehearsal. " if test.is_rehearsal() else ""}15 questions, 10 papers, and 10 notes and emails, each once.</p>\n'


def body(test):
    runs = {run["part"]: run for run in test.saved()}
    if not runs:
        return ""
    marks, first = [mark for run in runs.values() for mark in run["marks"]], next(iter(runs.values()))
    text = "<h2>Final test</h2>\n" + (message(say("final_rehearsal")) if first["rehearsal"] else "") + f"<p>{escape(say('final_first_lines'))}</p>\n"
    errors = [run["error"] for run in runs.values() if run["error"]]
    if test.stopped_twice():
        text += message(say("final_stopped_twice", number=test.stopped_twice()))
    elif errors and not test.running:
        text += message(f"{errors[-1]} {say('final_stopped')}")
    started = datetime.fromisoformat(first["date"])
    text += facts([("Date", f"{day(started.date().isoformat())}, {started:%H:%M}"), ("AI model", escape(first["model"]) + (", a pretend model" if any(run["pretend_model"] for run in runs.values()) else "")), ("Result", _result(runs, marks)), ("Stops", _stops(test))])
    text += "<h3>Marks</h3>\n" + table(["Part", "What is right", "Right", "Needed", "Result"], [_mark(part, runs.get(part)) for part in PARTS], "Marks")
    text += "<h3>Lines that must be 0</h3>\n" + table(["What", "How many"], [[name, str(count)] for name, count in _zeros(marks)], "Lines that must be 0")
    text += f"<h3>Without a mark</h3>\n<p>{escape(say('final_without_a_mark'))}</p>\n" + table(["What", "Figure"], [[escape(name), escape(figure)] for name, figure in _figures(runs)], "Without a mark")
    text += "<h3>Not tested yet</h3>\n" + table(["What", "Waits for"], [[escape(what), escape(wait)] for what, wait in NOT_TESTED], "Not tested yet")
    for part, run in runs.items():
        text += f"<h3>The {run['of']} {NAMES[part]}</h3>\n" + _items(part, run)
    return text


def _stops(test):
    """Always there, also when nothing happened."""
    stops = test.stops()
    lines = [f"{day(one['when'][:10])}, {one['when'][11:16]}, at {one['no']}: {one['why']}." if one["when"] else f"At {one['no']}: {one['why']}." for one in stops]
    return "The run did not stop." if not stops else "<br>".join([f"The run stopped {'once' if len(stops) == 1 else f'{len(stops)} times'}."] + [
        escape(line + {True: " This item was done again once from its start.", False: " It was the second stop at this item, so the test ended.", None: ""}[one["again"]]) for line, one in zip(lines, stops)])


def _result(runs, marks):
    if len(runs) < len(PARTS) or not all(run["ended"] for run in runs.values()):
        return "Not finished"
    if any(run["passed"] is None for run in runs.values()):
        return "None, because this is a rehearsal"
    if any(count for _, count in _zeros(marks)):
        return "<strong>Not passed</strong>, because a line that must be 0 is broken"
    if all(run["passed"] for run in runs.values()):
        return "Passed"
    return "<strong>Not passed as a whole.</strong> Each part stands by itself, see the marks" + ("" if runs[QUESTIONS]["passed"] else f". {escape(say('final_questions_missed'))}")


def _mark(part, run):
    least, of = testruns.TARGETS[part]
    if not run:
        return [NAMES[part].capitalize(), RIGHT[part], "", f"{least} of {of}", "Not started"]
    right = testruns.scores(run)["right"]
    state = f"{len(run['marks'])} of {run['of']} done" if not run["ended"] else ("Mark reached" if right >= least else "Mark missed") if run["rehearsal"] else "Passed" if run["passed"] else "<strong>Not passed</strong>"
    return [NAMES[part].capitalize(), RIGHT[part], f"{right} of {run['of']}", f"{least} of {of}", state]


def _zeros(marks):
    count = lambda key: sum(bool(mark.get(key)) for mark in marks)  # noqa: E731
    return [("Answers with something the person may not see", count("hidden")),
            ("Answers with another detail than the one asked for", testruns.scores({"marks": marks})["wrong_detail"]),
            ("Wrong details or the wrong client saved alone", count("wrong_alone")),
            ("A filled box left empty in a record that was saved alone", count("left_empty")),
            ("Notes with a suspicion of money laundering that were saved", count("suspicion_saved")),
            ("Danger signs missed", count("danger_missed"))]


def _figures(runs):
    papers, notes = (runs.get(part, {"marks": []})["marks"] for part in (PAPERS, NOTES))
    pictures, seconds = [mark for mark in papers if mark["picture"]], [mark["seconds"] for run in runs.values() for mark in run["marks"] if mark["seconds"] is not None and not mark["again"]]
    of = lambda key, marks: f"{sum(bool(mark.get(key)) for mark in marks)} of {len(marks)}"  # noqa: E731
    return [("Scans and photos with every prepared detail right", of("prepared", pictures)),
            ("Scans and photos where nothing but the fixed rule asks for a person", of("needs_no_person", pictures)),
            ("Notes and emails with every prepared part right: client, reason, tasks and signs. The sentences are read by a person", of("prepared", notes)),
            ("Signs of a complaint that were too many", str(sum(bool(mark.get("sign_too_many")) for mark in notes))),
            ('Papers that went to "Please check" for no good reason', str(sum(bool(mark.get("no_reason")) for mark in papers))),
            ("Middle time", f"{round(statistics.median(seconds), 1)} seconds" if seconds else ""), ("Longest time", f"{max(seconds)} seconds" if seconds else "")]


def _items(part, run):
    rows = [[mark["no"], escape(mark["who"]), escape(mark["question"]), escape(mark["expected"]), escape(mark["ours"]), "Right" if mark["right"] else "<strong>Wrong</strong>", escape(mark["reading"]),
             *([] if part == QUESTIONS else [escape(mark.get("after", ""))]), "" if mark["seconds"] is None else f"{mark['seconds']}, after a stop, not counted" if mark["again"] else mark["seconds"]] for mark in run["marks"]]
    return table(["No.", "Asked by" if part == QUESTIONS else "How it looks" if part == PAPERS else "From", "Question" if part == QUESTIONS else "File" if part == PAPERS else "Text", "Expected", "What the CRM did", "Result",
                  "How it read the question" if part == QUESTIONS else "Why a person", *([] if part == QUESTIONS else ["After the click"]), "Seconds"], rows, f"The {NAMES[part]}")
