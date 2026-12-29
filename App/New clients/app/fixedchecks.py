"""The fixed checks, for the test report: what each one is, how it ended, and what cannot be tested yet."""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from app import files

PROJECT = Path(__file__).resolve().parent.parent
COMMAND = PROJECT / "code-tests" / "run_on_copy.py"
RIGHT, WRONG = "Right", "Wrong"

STAND_INS = "The CRM and the AML agent were stand-ins in this test. The result is for this tool on its own. It has not been tested together with them."
CRM, AGENT, REVIEWS = "The CRM and its Ask box", "The real AML agent", "The section \"AML reviews\""
WAITING = [  # (what, what it is about, what it waits for, what is tested already)
    ("G28", "One question for each field, asked in the Ask box", CRM, "Nothing"),
    ("G11", "10 ways to ask why an application takes so long", CRM, "Nothing"),
    ("G10", "The link of the real AML agent gives only one of the 4 answers", AGENT, "The same with the stand-in"),
    ("G9", "Two applications with the AML team look the same", CRM, "The pages and their direct links. Not the answers in the Ask box"),
    ("G46", "Who sees the mark for the portal", CRM, "The pages and the rules for each job. Not the Ask box and its spreadsheets"),
    ("G49", "A paper that the AML team asked for looks like any other one", CRM, "The pages, the contact entries and the rules for each job. Not the Ask box and its spreadsheets"),
    ("G64", "A call that the AML team asks for", REVIEWS, "Nothing on the pages here shows it, and no account opens before the answer. The call itself is recorded there"),
    ("G66", "A call that the AML team asks for, beside a call about a question", REVIEWS, "Nothing on the pages here shows it. The call itself is recorded there"),
    ("PAG-06, PAG-07", "The Ask box on the pages of this tool", CRM, "Nothing"),
    ("ACC-01 to ACC-03", "Who gets which answer in the Ask box", CRM, "The pages and the rules for each job. Not the Ask box"),
]
NOT_RUN = {"G1": "Nice to have: the Wi-Fi is switched off. It needs a person at the laptop, and the test does not fail without it."}
ABOUT_AML = ("G9", "G10", "G46", "G49", "G12", "G17", "G33", "G54", "G55", "G57", "G60", "G62", "G63", "G64", "G65", "G66")  # who may see what about the AML team's work
HALF_TESTED = {"G9", "G10", "G46", "G49", "G64", "G66"}
OTHERS = {name for name, *_ in WAITING} | set(NOT_RUN)


def listed():
    """[(number, check, expected)] without those for later."""
    rows = re.findall(r"^\| (G\d+) \| (.+?) \| (.+?) \|$", (PROJECT / "fixed-checks.md").read_text(encoding="utf-8"), re.MULTILINE)
    return [(number, _plain(check), _plain(expected)) for number, check, expected in rows if not check.startswith("**Later")]


def tested_here():
    return [one for one in listed() if one[0] not in OTHERS]


def _plain(text):
    return re.sub(r"\*\*|`", "", text)


def run():
    """Runs all code tests on a copy of this tool, which takes some minutes. Gives (the result of the command, or what went wrong)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        file = Path(place) / "result.json"
        ended = subprocess.run([sys.executable, str(COMMAND), "--checks", "--result", str(file)], cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if ended.returncode == files.ENDED_BY_A_REFUSAL:
            files.also_refused(files.OF_THE_CODE_TESTS)
            raise files.Held(files.OF_THE_CODE_TESTS)
        if not file.exists():
            raise RuntimeError(f"The code tests did not end: {ended.stderr[-300:]}")
        return looked_at(json.loads(files.read_text(file, files.OF_THE_CODE_TESTS)))


def looked_at(result):
    """When Windows refused a file in the code tests, their result does not count. But a check about AML that failed for another reason stays "Fail"."""
    if result.get("refused"):
        files.also_refused(files.OF_THE_CODE_TESTS)
        if not set(result["failed_for_another_reason"]) & set(ABOUT_AML):
            raise files.Held(files.OF_THE_CODE_TESTS)
    return result


def none_ran(name, why):
    """The code tests could not give a result, for another reason than a refused file."""
    return [{"no": number, "set": name, "scan": False, "seconds": None, "broken": [], "parts": [{"name": check, "expected": expected, "ours": f"The code tests stopped: {why}", "state": WRONG}]}
            for number, check, expected in tested_here()]


def marks(result, name):
    """One mark for each check that this tool can be tested with alone. Without a test it has not passed.
    A check of which one half waits for another tool has a mark only when a test of the other half failed. It never counts as passed."""
    found = []
    for number, check, expected in listed():
        passed, tests = result["checks"].get(number, (0, 0))
        if number in OTHERS and (number not in HALF_TESTED or tests and passed == tests):
            continue
        ours = f"{passed} of {tests} code test{'' if tests == 1 else 's'} passed" if tests else "No code test names this check"
        found.append({"no": number, "set": name, "scan": False, "seconds": None, "broken": [], "parts": [{"name": check, "expected": expected, "ours": ours, "state": RIGHT if tests and passed == tests else WRONG}]})
    return found
