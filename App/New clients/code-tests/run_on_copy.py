"""Runs all tests that need no AI model on a copy of this tool, with other rules or texts.

    python code-tests/run_on_copy.py --rules new-rules.json --texts new-texts.json --result result.json

Without --rules or --texts, the copy keeps the file that the tool has now. Nothing in this project is changed.
When Windows refuses a file for more than 10 seconds, the command ends with the number 75, or the result says in how many files of tests that happened.
With --checks, the result also says for each fixed check of section 10 how many of its tests passed, and the same for each file of tests. A test belongs to a check when its own words, or those of its class, name it.
A test that did not start, did not end or was skipped never counts as passed (section 7 of change-package.md of the change agent).
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from app import files  # noqa: E402
FROM_THE_OTHER_TOOLS = ["Shared", "Programs/settings.json", "Programs/fields.json", "Programs/app/static/base.css", "Programs/tests/papers",
                        "Shared/Clients/client-records.xlsx", "Shared/Clients/client-contacts.xlsx"]
NEVER_COPIED = "app-data", ".venv", "__pycache__", "final*", "expected-answers*"  # the hidden one-time tests, and the right answers that the AML agent never reads
ITSELF = "test_run_on_copy"
LONGEST = 15 * 60  # seconds for one file of tests
NOT_STARTED, NO_TEST = "did not start", "no test ran"


def copy_to(place, rules=None, texts=None):
    """Only what the tests need. The real data, the passwords and the hidden one-time tests stay where they are."""
    project = place / PROJECT.name
    files.copy_folder(PROJECT, project, files.OF_THE_CODE_TESTS, leave=NEVER_COPIED)
    for name in FROM_THE_OTHER_TOOLS:
        start, end = PROJECT.parent / name, place / name
        files.make_folder(end.parent, files.OF_THE_CODE_TESTS)
        files.copy_folder(start, end, files.OF_THE_CODE_TESTS, leave=NEVER_COPIED) if start.is_dir() else files.copy(start, end, files.OF_THE_CODE_TESTS)
    for file, name in ((rules, "rules.json"), (texts, "texts.json")):
        if file:
            files.copy(file, project / name, files.OF_THE_CODE_TESTS)
    return project


def run(rules=None, texts=None, only=None, checks=False):
    """only: names of test files. None means all of them. checks: also {"G2": [tests that passed, all its tests]}."""
    began = time.monotonic()
    names = sorted(file.stem for file in (PROJECT / "code-tests").glob("test_*.py") if checks or file.stem != ITSELF) if only is None else only
    problem = next((f"{Path(file).name} cannot be read" for file in (rules, texts) if file and not _content(file)), "")
    if problem:
        results, named = [_none_ran(name, f"{NOT_STARTED}, {problem}") for name in names], {}
    else:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
            project = copy_to(Path(place), rules, texts)
            named = _checks_of(project, names) if checks else {}
            with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as workers:
                results = list(workers.map(lambda name: _run_one(project, name), names))
    if not any(one["run"] for one in results):
        results.append(_none_ran("", NO_TEST))
    passed = {one for result in results for one in result.get("passed_tests", ())}
    held = {name for name, one in zip(names, results) if one.get("refused")}
    count, failed = (sum(one[key] for one in results) for key in ("run", "failed"))
    skipped = sum((Counter(one["skipped"]) for one in results), Counter())
    return {"tool": "5 Onboarding", "rules_version": _content(rules or PROJECT / "rules.json").get("rules_version"), "run": count, "passed": count - failed, "failed": failed,
            "failed_cases": [case for one in results for case in one["failed_cases"]], "skipped": skipped.total(), "skipped_cases": [f"{why}: {number} test{'' if number == 1 else 's'}" for why, number in sorted(skipped.items())],
            "could_not_finish": problem, "seconds": round(time.monotonic() - began)} | ({"checks": {check: [len(tests & passed), len(tests)] for check, tests in sorted(named.items(), key=lambda one: int(one[0][1:]))},
                                                                               "files": {name: [one["run"] - one["failed"], one["run"] + sum(one["skipped"].values())] for name, one in zip(names, results)},
                                                                               "refused": len(held), "failed_for_another_reason": sorted(check for check, tests in named.items() if any(test.partition(".")[0] not in held for test in tests - passed))} if checks else {})


def _content(file):
    """Empty when the file is not there or cannot be read. Then no test can start."""
    try:
        content = json.loads(Path(file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return content if isinstance(content, dict) else {}


def _checks_of(project, names):
    """{check: its tests}, read from the files and not from what ran, so that a test that did not start is missed."""
    found = {}
    for name in names:
        file = project / "code-tests" / f"{name}.py"
        for group in ast.parse(file.read_text(encoding="utf-8")).body if file.is_file() else ():
            for test in group.body if isinstance(group, ast.ClassDef) else ():
                if isinstance(test, ast.FunctionDef) and test.name.startswith("test"):
                    for check in re.findall(r"\bG\d+\b", f"{ast.get_docstring(group)} {ast.get_docstring(test)}"):
                        found.setdefault(check, set()).add(f"{name}.{group.name}.{test.name}")
    return found


def _none_ran(name, why):
    """Tests that did not run count as one failed test, so that nobody reads "0 failed"."""
    return {"run": 1, "failed": 1, "failed_cases": [f"{name}: {why}" if name else why], "skipped": {}}


def _run_one(project, name):
    """A program of its own for each file, so that the copy is used and nothing of this project."""
    if not (project / "code-tests" / f"{name}.py").is_file():
        return _none_ran(name, "no such test")
    try:
        ended = subprocess.run([sys.executable, "code-tests/run_on_copy.py", "--one", name], cwd=project, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=LONGEST)
        return json.loads(ended.stdout.splitlines()[-1])
    except subprocess.TimeoutExpired:
        return _none_ran(name, "did not end")
    except (IndexError, ValueError):
        return _none_ran(name, NOT_STARTED)


class Counted(unittest.TextTestResult):
    """Remembers which tests started."""

    def __init__(self, *given, **more):
        super().__init__(*given, **more)
        self.started = set()

    def startTest(self, test):
        super().startTest(test)
        self.started.add(test.id())


def _all_in(tests):
    return [one for part in tests for one in _all_in(part)] if isinstance(tests, unittest.TestSuite) else [tests.id()]


def _one(name):
    """Inside the copy: runs one file of tests and prints the result."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        tests = unittest.defaultTestLoader.loadTestsFromName(name)
    except unittest.SkipTest as why:  # the whole file, before its first test
        return print(json.dumps({"run": 0, "failed": 0, "failed_cases": [], "skipped": {str(why): 1}}))
    listed = _all_in(tests)
    result = unittest.TextTestRunner(stream=sys.stderr, resultclass=Counted).run(tests)
    print(json.dumps(_result(name, listed, result)))


def _result(name, listed, result):
    whole = lambda test: getattr(test, "test_case", test)  # noqa: E731  a test with several cases in it counts once
    wrong = [test for test, _ in result.failures + result.errors] + result.unexpectedSuccesses
    if any(type(test).__name__ == "_FailedTest" for test in wrong):
        return _none_ran(name, NOT_STARTED)
    failed, before = {whole(test).id() for test in wrong}, {test.id() for test in wrong if not isinstance(test, unittest.TestCase)}  # before: what stands before the tests of a class stopped
    skipped, unstarted = {}, [test for test in listed if test not in result.started]
    for test, why in result.skipped:
        for one in [whole(test).id()] if isinstance(test, unittest.TestCase) else [one for one in unstarted if _belongs(one, test.id())]:
            skipped[one] = why
    skipped = {one: why for one, why in skipped.items() if one not in failed}
    ran = len(result.started - set(skipped)) + len(before)
    if not ran and not skipped:
        return _none_ran(name, NOT_STARTED)
    cases = [f"{name}: {NOT_STARTED}, {test}" if test.id() in before else str(test) for test in wrong]
    return {"run": ran, "failed": len(failed), "failed_cases": cases, "skipped": Counter(skipped.values()), "passed_tests": sorted(result.started - failed - set(skipped)), "refused": len(files.noted)}


def _belongs(test, group):
    """group: such as "setUpClass (test_rules.TheFiles)"."""
    return test.startswith(group.partition("(")[2].rstrip(")") + ".")


if __name__ == "__main__":
    wanted = argparse.ArgumentParser(description="Runs the tests on a copy with other rules or texts.")
    for option in ("--rules", "--texts", "--result", "--one"):
        wanted.add_argument(option)
    wanted.add_argument("--only", nargs="*", help="names of test files, such as test_rules")
    wanted.add_argument("--checks", action="store_true", help="also the result of each fixed check of section 10")
    chosen = wanted.parse_args()
    if chosen.one:
        _one(chosen.one)
    else:
        file = Path(chosen.result or "result.json")
        try:
            files.delete(file, files.OF_THE_CODE_TESTS)  # an older result must not stay there when this run stops
            found = run(chosen.rules, chosen.texts, chosen.only, chosen.checks)
            files.save(file, json.dumps(found, ensure_ascii=False, indent=1), files.OF_THE_CODE_TESTS)
        except files.Held as held:
            print(held, file=sys.stderr)
            sys.exit(files.ENDED_BY_A_REFUSAL)
        print(json.dumps(found, ensure_ascii=False, indent=1))
        sys.exit(f"Could not finish: {found['could_not_finish']}" if found["could_not_finish"] else bool(found["failed"]))
