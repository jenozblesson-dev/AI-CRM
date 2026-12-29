"""The Tests page of the team leader: start a run, and read the report."""
from datetime import datetime
from html import escape
from urllib.parse import quote

from app import final_page, testruns
from app.pages import day, facts, table


def _reached(run):
    of = run["set_size"]
    if run["passed"] is None:
        return f"Neither reached nor missed: {run['of']} of the {of} were asked" if run["ended"] else "The run was stopped"
    return "Reached" if run["passed"] else "Not reached"


def body(runs, name, final):
    names = [one for one in runs.names() if runs.load(one)["part"] not in final_page.PARTS]
    text = final_page.start(final) + final_page.body(final) + "<p>This runs one of the practice sets, item by item, and compares each result with the right one.</p>\n"
    if runs.running:
        text += '<p role="status">A run is going on now. Open this page again to see how far it is.</p>\n'
    else:
        text += '<form method="post" action="/tests"><button name="part" value="Questions about client records">Ask the 30 questions about client records</button>\n<button name="part" value="Questions">Ask all 40 questions</button>\n<button name="part" value="Papers">Read the 30 papers</button>\n<button name="part" value="Notes">Read the 20 notes and emails</button>\n<button name="part" value="More questions" class="quiet">Ask 12 more questions</button>\n<button name="part" value="New questions" class="quiet">Ask 12 new questions</button>\n<button name="part" value="Fresh questions" class="quiet">Ask 12 fresh questions</button></form>\n'
    run = runs.load(name or (names[0] if names else ""))
    if not run:
        return text
    if len(names) > 1:
        text += "<p>All runs: " + ", ".join(f'<a href="/tests?run={quote(one)}">{escape(one)}</a>' for one in names) + "</p>\n"
    return text + report(run, runs.running == run["name"])


def report(run, running):
    when = datetime.fromisoformat(run["date"])
    score = testruns.scores(run)
    head = [("Date", f"{day(when.date().isoformat())}, {when:%H:%M}"), ("AI model", escape(run["model"]))]
    if not run["ended"]:
        state = "This run is going on" if running else f"The run stopped. {escape(run['error'] or 'The app was closed.')}"
        head.append(("State", f"{state}, after {len(run['marks'])} items" if running else f"{state} {len(run['marks'])} items were finished."))
    else:
        least, of = testruns.STOP_BELOW.get(run["part"], (0, 0))
        needed = f"To go on building, at least {least} of {of} are needed" if least else "This set has no pass mark"
        if run["part"] == testruns.NOTES:
            head += [("Notes with every part right", f"{score['right']} of {run['of']}. {needed.replace('To go on building', 'For the pass mark')}"),
                     ("Notes with a suspicion of money laundering that would be saved", str(sum(not mark["right"] and "Money laundering" in mark["expected"] for mark in run["marks"])))]
        elif run["part"] != testruns.PAPERS:
            head += [("Questions right", f"{score['right']} of {run['of']}. {needed}"), ("Answers with something the person may not see", str(score["hidden"])),
                     ("Another detail given for one that we do not hold or may not show", f"{score['wrong_detail']} of {score['not_held']} such questions. It must be 0")]
        else:
            head += [("Papers that the AI read fully right", f"{score['right']} of {run['of']}"), ("Papers that need no person", f"{score['alone']} of {run['of']}"), ("Scans and photos fully right", f"{score['pictures_right']} of {score['pictures']}. {needed}")]
        if any("by" in mark for mark in run["marks"]):  # section 10, "Code or AI"
            head += [("Answered by the AI model", f"{score['by_model']} right"), ("Answered by a fixed rule", f"{score['by_rule']} right")]
        if run["part"] == testruns.PAPERS:
            to_choose = sum(mark.get("to_choose", 0) for mark in run["marks"])
            head += [("Details that a person has to choose, because the two readings differ", f"{to_choose}. The reading of the second tool was right for {sum(mark.get('second_right', 0) for mark in run['marks'])} of them"),
                     ("Types that only the words on the paper named", str(sum(bool(mark.get("only_the_rule")) for mark in run["marks"])))]
            head.append(("Details on the paper that we would ask the client for", str(sum(mark.get("asks_for_nothing", 0) for mark in run["marks"]))))
        if run["part"] == testruns.NOTES:
            head.append(("Saved alone with a wrong reason or sign", str(sum(bool(mark.get("wrong_judgement_alone")) for mark in run["marks"]))))
        if "passed" in run:  # not in a run from before TST-03
            head += [("Saved alone with something wrong", str(sum(bool(mark.get("wrong_alone")) for mark in run["marks"])))] if run["part"] in (testruns.PAPERS, testruns.NOTES) else []
            least, of = testruns.TARGETS.get(run["test_set"], (0, 0))
            head.append(("Pass mark for version 1", "This set has none" if not least else f"{_reached(run)}. At least {least} of {of}, and nothing that must be 0" + (". A pretend AI model never counts" if run["pretend_model"] else "")))
        head += [("Middle time", f"{score['middle']} seconds"), ("Longest time", f"{score['longest']} seconds")]
    rows = [[mark["no"], escape(mark["part"]), escape(mark["who"]), escape(mark["question"]), escape(mark["expected"]), escape(mark["ours"]),
             "Pass" if mark["right"] else "<strong>Fail</strong>", escape(mark["reading"]), escape(mark.get("by", "")), mark["seconds"] if mark["seconds"] is not None else ""] for mark in run["marks"]]
    return "<h2>Report</h2>\n" + facts(head) + table(
        ["No.", "Part", *(["Asked by", "Question"] if run["part"] != testruns.PAPERS else ["How it looks", "File"]), "Expected", "What the CRM did", "Result",
         "How it read the question" if run["part"] != testruns.PAPERS else "Second reading", "Who gave the answer", "Seconds"], rows, "Report")
