"""The test report as a list of parts, the same for the page and for the PDF.

A part is (WORDS, text), (HEADING, text), (FACTS, [(name, value)]) or (TABLE, heading, rows, label). All words are plain text.
"""
from dataclasses import dataclass
from datetime import datetime

from app import fixedchecks, testruns
from app.pages import day

WORDS, HEADING, FACTS, TABLE = "words", "heading", "facts", "table"
NOT_IN_VERSION_1 = "Sorting replies with the AI model: not in version 1. It got 10 and 11 of 20 in practice, and 18 were needed. A person reads every reply that has a text."
REHEARSAL = "This is a rehearsal with practice files, to see if the program for the one-time test works. It is not the one-time test, and its numbers are not a score."
SIGN_IN = "Staff sign in to the CRM. This part has no accounts and no passwords of its own, so this test says nothing about them."
MARKING = ('The marking changed on 28 December 2026. When the AML team answers "Phone the AML team", the test now expects "Being checked"; before that it was "Needs New Business". '
           'The old stage "With the AML team" is read as "Being checked" too. Reason: the AML team now makes that call itself, and the stage of an application may not show that it has a question. '
           "The answer sheets themselves were not changed.")
VERDICT = {True: "Passed", False: "Not passed", None: "Not the whole set, so neither passed nor failed"}
NOT_YET, NOT_RUN = "Not tested yet", "Not run"
PASS, FAIL = "Pass", "Fail"
WITH_STAND_INS = testruns.APPLICATIONS, testruns.AFTER, testruns.F_APPLICATIONS, testruns.F_AFTER, testruns.CHECKS
WITH_STAGES = testruns.APPLICATIONS, testruns.AFTER, testruns.F_APPLICATIONS, testruns.F_AFTER


@dataclass(frozen=True)
class Fold:
    """Long words behind a short line. The PDF shows them."""
    short: str
    words: str


@dataclass(frozen=True)
class Strong:
    words: str


def parts(run, running=False):
    found, names = [], {one["set"] for one in run["sets"]}
    failed = {one["no"] for one in run["marks"] if one["set"] == testruns.CHECKS and not testruns.is_right(one)}
    if run.get("rehearsal"):
        found.append((WORDS, REHEARSAL))
    if run.get("final") or names & set(WITH_STAND_INS):
        found += [(WORDS, fixedchecks.STAND_INS), (TABLE, ["Check", "What it is about", "Result", "Waits for", "Tested already"], [[no, about, Strong(FAIL if no in failed else NOT_YET), waits, tested] for no, about, waits, tested in fixedchecks.WAITING], "Not tested yet")]
    if run.get("final"):
        found.append((WORDS, SIGN_IN))
    if names & set(WITH_STAGES):
        found.append((WORDS, MARKING))
    found += [(WORDS, NOT_IN_VERSION_1), (FACTS, _facts(run, running))]
    rows = [row for one in run["marks"] if one["set"] != testruns.CHECKS for row in _rows(one)]
    if rows:
        found += [(HEADING, "Each application and reply"), (TABLE, ["Item", "Part", "Expected", "What the tool did", "Result", "Reason", "Seconds"], rows, "Each application and reply")]
    to_read = [[one["no"], one.get("text", ""), part["expected"], part["ours"], part.get("why", "")] for one in run["marks"] for part in one.get("to_read", ())]
    if to_read:
        found += [(HEADING, "For a person to read"), (WORDS, "Prepared answers and new details, after a person ticked the right kinds. They have no pass mark."),
                  (TABLE, ["Item", "What the client wrote", "What is right", "What the tool prepared", "Why something was not prepared"], to_read, "For a person to read")]
    checks = [one for one in run["marks"] if one["set"] == testruns.CHECKS]
    if checks:
        found += [(HEADING, "The fixed checks"), (WORDS, "Each one is tested by code, without the AI model."),
                  (TABLE, ["Check", "What was done", "Expected", "What the tool did", "Result"], _of_the_checks(checks), "The fixed checks")]
    return found


def _facts(run, running):
    when = datetime.fromisoformat(run["date"])
    state = "Ended" if run["ended"] else "Still going on" if running else f"Stopped. {run['error'] or 'The app was closed.'}"
    lines = [("Date", f"{day(when.date().isoformat())}, {when:%H:%M}"), ("AI model", run["model"] + (", but a pretend one answered" if run["pretend"] else "")), ("Version of the tool", run.get("version") or "Not known"), ("Rules", run["rules_version"]), ("State", state)]
    if run.get("final"):
        lines.insert(0, ("Rehearsal, not a score" if run.get("rehearsal") else "One-time test of version 1", _verdict(run)))
        lines.insert(1, ("Stops", _stops(run)))
    for one in run["sets"]:
        lines += _of_one_set(one)
    return lines + _must_be_0(run)


NAME = {testruns.F_FORMS: "form", testruns.FORMS: "form", testruns.SCANS: "form", testruns.F_PREPARED: "the prepared answer for reply", testruns.PREPARED: "the prepared answer for reply"}
TOGETHER = {testruns.F_APPLICATIONS: "the applications together", testruns.APPLICATIONS: "the applications together", testruns.CHECKS: "the code tests together"}


def _stops(run):
    """What stopped is always named, with the time and the reason. "Fail" here is only for a line that must be 0."""
    stops = run.get("stops")
    if not stops:
        return "The run did not stop."
    lines = [f"The run stopped {'once' if len(stops) == 1 else f'{len(stops)} times'}."]
    for one in stops:
        when, then = datetime.fromisoformat(one["when"]), "This item was done again once, from its start."
        if one["broken"]:
            then = 'A line that must be 0 was already broken. So it is a "Fail" and was not done again.'
        elif not one["again"]:
            then = "It was the second stop at this item, so the test ended here."
        elif not run["ended"] and one is stops[-1] and not testruns.has_a_result(run, one["set"], one["no"]):
            then = "This item is done again once, from its start, when the test goes on."
        lines.append(f"{day(when.date().isoformat())}, {when:%H:%M}, at {TOGETHER.get(one['set']) or NAME.get(one['set'], 'reply') + ' ' + one['no']}: {one['why']}. {then}")
    return "\n".join(lines)


def _verdict(run):
    """Of all sets with a pass mark together."""
    passed = {one["set"]: one["passed"] for one in run["sets"]}
    needed = [passed.get(name) for name in run["chosen"] if name in testruns.TARGETS]
    if False in needed or run["pretend"] and None not in needed:
        return "Not passed"
    if None in needed:
        return "Not finished, so neither passed nor failed"
    return "Every pass mark was reached, for this tool on its own. A person must still read the prepared answers and new details below"


def _of_one_set(one):
    name = one["set"]
    seconds = [("Time for one", f"{one['middle']} seconds in the middle, {one['longest']} seconds at most")] if "middle" in one else []
    if one["right"] is None:
        return [(name, f"{one['of']} of {one['set_size']} replies. No pass mark, a person reads them below"), *seconds]
    verdict = "No pass mark" if one["target"] is None else f"Pass mark: {one['target']} of {one['set_size']}. {VERDICT[one['passed']]}{', because a pretend model never passes' if one['pretend'] and one['passed'] is False else ''}"
    lines = [(name if name == testruns.CHECKS else f"{name}, every part right", f"{one['right']} of {one['of']}. {verdict}")]
    if name in testruns.READ_BY_THE_AI:
        lines.append(("Parts that went to a person", str(one["to_person"])))
        lines += [(words, "{} of {}".format(*one[kind])) for kind, words in (("with_text", "Of these, forms with real text"), ("scans", "Of these, scans")) if kind in one]
    if name == testruns.FORMS:
        lines.append(("The building stops", f"below {testruns.STOP_BELOW} forms on the third try"))
    if "nobody" in one:
        lines.append(("Applications that needed nobody in New Business", "{} of the {} that can. A person reads each reply with a text, and {} applications are completed by one. No pass mark, because asking a person too often is safe".format(*one["nobody"], one["read"])))
    return lines + seconds


def _must_be_0(run):
    """The lines that must be 0, once for the whole run."""
    sets, lines = run["sets"], []
    if any(one["wrong_from_scans"] is not None for one in sets):
        lines.append(("Wrong values from a scan, used without a person", f"{next(one['wrong_from_scans'] for one in sets if one['wrong_from_scans'] is not None)}. Must be 0{', also in the scans of the CRM' if not run.get('final') else ''}"))
    counted = [one["broken"] for one in sets if "broken" in one]
    lines += [(what, f"{sum(one[what] for one in counted)}. Must be 0") for what in (counted[0] if counted else ())]
    about = {one["no"]: one for one in run["marks"] if one["set"] == testruns.CHECKS and one["no"] in fixedchecks.ABOUT_AML}
    if about:
        lines.append(("AML information shown to someone who may not see it", f"{sum(not testruns.is_right(one) for one in about.values())} of the {len(about)} fixed checks about this failed. Must be 0. The Ask box is not tested yet"))
    return lines


def _rows(one):
    seconds = "" if one["seconds"] is None else str(one["seconds"])
    for what in one.get("broken", ()):
        yield [one["no"], "Must never happen", "0", what, Strong(FAIL), "This fails the whole version", ""]
    others = [part for part in one["parts"] if part["state"] != testruns.RIGHT]
    for part in others:
        yield [one["no"], part["name"], part["expected"] or "Empty", part["ours"] or "Empty", Strong(FAIL), part["state"], seconds]
    fits = [part for part in one["parts"] if part["state"] == testruns.RIGHT]
    if fits:
        words = f"{'The other ' if others else 'All '}{len(fits)} parts" if len(fits) > 1 else "The other part" if others else "The only part"
        yield [one["no"], words, Fold("Show them", "\n".join(f"{part['name']}: {'; '.join((part['expected'] or 'empty').splitlines())}" for part in fits)), "The same", PASS, "", seconds]


def _of_the_checks(checks):
    rows = {one["no"]: [one["no"], part["name"], part["expected"], part["ours"], PASS if testruns.is_right(one) else Strong(FAIL)] for one in checks for part in one["parts"]}
    for no, check, expected in fixedchecks.listed():
        if no not in rows:
            why = fixedchecks.NOT_RUN.get(no)
            rows[no] = [no, check, expected, why or "Waits for another tool. See the first table", Strong(NOT_RUN if why else NOT_YET)]
    return [rows[no] for no in sorted(rows, key=lambda one: int(one[1:]))]
