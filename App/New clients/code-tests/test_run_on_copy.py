"""G45: one command tests a copy of this tool with other rules. When a result counts stands in section 7 of change-package.md of the change agent."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import company_numbers
import run_on_copy
from helpers import PROJECT, fingerprints, unittest

from app import files, rules, texts


class ClosedFiles(unittest.TestCase):
    """The hidden final tests and the right answers of the AML agent are never opened, copied or compared, not even as a fingerprint."""
    names = "final-questions.xlsx", "expected-answers.xlsx", "tests/final/answers.xlsx", "tests/final/applications/FA-01/01 Application form.pdf"

    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.project = Path(place.name) / "tool"
        for name in (*self.names, "tests/open.txt"):
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text("x", encoding="utf-8")

    def test_no_test_opens_them(self):
        opened, real = [], Path.read_bytes
        with mock.patch.object(Path, "read_bytes", lambda file: opened.append(file.name) or real(file)):
            found = fingerprints(self.project)
        self.assertEqual((opened, [Path(one).name for one in found]), (["open.txt"], ["open.txt"]))

    def test_no_copy_holds_them(self):
        files.copy_folder(self.project, self.project.parent / "copy", files.OF_THE_CODE_TESTS, leave=run_on_copy.NEVER_COPIED)
        self.assertEqual([file.name for file in (self.project.parent / "copy").rglob("*") if file.is_file()], ["open.txt"])


class RunOnCopy(unittest.TestCase):
    """G45"""
    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.place = Path(place.name)

    def file(self, change):
        content = rules.load()
        change(content)
        file = self.place / "other-rules.json"
        file.write_text(json.dumps(content), encoding="utf-8")
        return file

    def ours(self):
        return fingerprints(PROJECT)

    def test_the_result_names_the_failed_cases_and_nothing_of_the_tool_changes(self):
        before = self.ours()
        good = run_on_copy.run(self.file(lambda content: content["rules"]["close_after"]["values"].append({"from": "2027-02-01", "value": 20})), only=["test_rules", "test_aml"])
        self.assertEqual((good["failed"], good["failed_cases"], good["passed"]), (0, [], good["run"]))
        self.assertGreater(good["run"], 15)
        bad = run_on_copy.run(self.file(lambda content: content["rules"]["close_after"]["cites"][0].update(line="This line is in no document")), only=["test_rules"])
        self.assertEqual((bad["failed"], bad["passed"]), (1, bad["run"] - 1))
        self.assertIn("close_after", bad["failed_cases"][0])
        self.assertEqual(self.ours(), before)

    def tried(self, *options):
        """Runs the command as a person does. Gives what it wrote into the file and how it ended."""
        file = self.place / "result.json"
        file.write_text('{"run": 400, "failed": 0}', encoding="utf-8")  # of an older run
        ended = subprocess.run([sys.executable, PROJECT / "code-tests" / "run_on_copy.py", *options, "--result", file], capture_output=True, text=True, encoding="utf-8")
        return json.loads(file.read_text(encoding="utf-8")), ended.returncode

    def test_a_file_of_tests_that_cannot_start_counts_as_failed(self):
        """Such as when what stands above the first test needs a text that is missing. The last part uses a real text and the command itself."""
        content = texts.load()
        del content["suspicion"]
        other = self.place / "other-texts.json"
        other.write_text(json.dumps(content), encoding="utf-8")
        for text, only in ("raise KeyError(1)", "test_x"), ("import unittest\n\n\nclass A(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n        raise KeyError(1)\n\n    def test_a(self):\n        pass", "test_x"), ("raise SystemExit", "test_x"):
            with self.subTest(text):
                (self.place / f"{only}.py").write_text(text, encoding="utf-8")
                with mock.patch.object(run_on_copy, "copy_to", side_effect=self.copy_with(self.place / f"{only}.py")):
                    result = run_on_copy.run(only=[only, "test_aml"])
                self.assertEqual(result["failed"], 1)
                self.assertTrue(result["failed_cases"][0].startswith(f"{only}: did not start"), result["failed_cases"])
                self.assertEqual(result["run"], result["passed"] + 1)
        result, code = self.tried("--texts", other, "--only", "test_replies")
        self.assertGreater(result["failed"], 0)
        self.assertEqual((result["run"], code), (result["passed"] + result["failed"], 1))

    def copy_with(self, file):
        def copy(*given, copy_to=run_on_copy.copy_to):
            project = copy_to(*given)
            (project / "code-tests" / file.name).write_bytes(file.read_bytes())
            return project
        return copy

    def test_rules_that_cannot_be_read(self):
        """An older result with "0 failed" must not stay there."""
        other = self.place / "other-rules.json"
        other.write_text("{", encoding="utf-8")
        for option in other, self.place / "is-not-there.json":
            result, code = self.tried("--rules", option, "--only", "test_rules", "test_aml")
            self.assertEqual((result["run"], result["passed"], result["failed"], code), (2, 0, 2, 1))
            for name, case in zip(("test_rules", "test_aml"), result["failed_cases"], strict=True):
                self.assertTrue(case.startswith(f"{name}: did not start, {option.name} cannot be read"), case)
            self.assertIn(f"{option.name} cannot be read", result["could_not_finish"])

    def test_a_name_that_is_not_there(self):
        result, code = self.tried("--only", "test_rulse", "test_aml")
        self.assertEqual((result["failed"], result["failed_cases"], code), (1, ["test_rulse: no such test"], 1))
        self.assertGreater(result["passed"], 0)

    def with_file(self, text, only=("test_x",)):
        file = self.place / "test_x.py"
        file.write_text(f"import time\nimport unittest\n\n\n{text}\n", encoding="utf-8")
        with mock.patch.object(run_on_copy, "copy_to", side_effect=self.copy_with(file)):
            return run_on_copy.run(only=list(only))

    def test_a_file_that_does_not_end(self):
        with mock.patch.object(run_on_copy, "LONGEST", 3):
            result = self.with_file("time.sleep(60)")
        self.assertEqual((result["run"], result["passed"], result["failed"], result["failed_cases"]), (1, 0, 1, ["test_x: did not end"]))

    def test_a_run_without_any_test_is_no_pass(self):
        self.assertEqual(self.with_file("")["failed_cases"], ["test_x: did not start"])
        everything_skipped = self.with_file("class A(unittest.TestCase):\n    @unittest.skip('later')\n    def test_a(self):\n        pass")
        self.assertEqual([everything_skipped[key] for key in ("run", "passed", "failed", "failed_cases", "skipped", "skipped_cases")], [1, 0, 1, ["no test ran"], 1, ["later: 1 test"]])
        result, code = self.tried("--only")
        self.assertEqual((result["run"], result["failed"], result["failed_cases"], code), (1, 1, ["no test ran"], 1))

    def test_a_file_in_which_everything_was_skipped_did_start(self):
        one = "class A(unittest.TestCase):\n    def test_a(self):\n        pass"
        for text in one.replace("    def", "    @unittest.skip('later')\n    def"), f"raise unittest.SkipTest('later')\n{one}", f"def setUpModule():\n    raise unittest.SkipTest('later')\n\n\n{one}":
            with self.subTest(text):
                result = self.with_file(text, only=("test_x", "test_aml"))
                self.assertEqual((result["failed"], result["failed_cases"], result["skipped_cases"]), (0, [], ["later: 1 test"]))
                self.assertEqual(result["run"], result["passed"])

    def test_a_skipped_test_never_counts_as_passed(self):
        text = """class A(unittest.TestCase):
    def test_a(self):
        pass

    @unittest.skip("needs the AI model")
    def test_b(self):
        pass

    def test_c(self):
        for one in 1, 2:
            with self.subTest(one):
                self.skipTest("needs the AI model")


class B(A):
    @classmethod
    def setUpClass(cls):
        raise unittest.SkipTest("needs the laptop")"""
        result = self.with_file(text)
        self.assertEqual([result[key] for key in ("run", "passed", "failed", "skipped", "skipped_cases")], [1, 1, 0, 5, ["needs the AI model: 2 tests", "needs the laptop: 3 tests"]])

    def test_two_failed_cases_with_the_same_name_count_twice(self):
        result = self.with_file("class A(unittest.TestCase):\n    def test_a(self):\n        for one in 1, 2:\n            with self.subTest(one):\n                self.fail()\n\n\nclass B(A):\n    pass")
        self.assertEqual((result["run"], result["passed"], result["failed"]), (2, 0, 2))
        for group in "test_x.A.test_a", "test_x.B.test_a":
            self.assertTrue(any(group in case for case in result["failed_cases"]), result["failed_cases"])

    def test_a_sentence_with_a_number_on_a_page_of_a_copy_is_found(self):
        """G43"""
        copy = run_on_copy.copy_to(self.place)
        page = copy / "app" / "checkpage.py"
        page.write_text(page.read_text(encoding="utf-8") + '\nPROMISE = "We answer within 5 working days."\n', encoding="utf-8")
        self.assertEqual([(file, words) for file, _, words in company_numbers.in_project(copy, rules.load())], [("checkpage.py", "5 working days")])

    def test_each_fixed_check_has_its_own_result(self):
        """For the test report: a check passes only when each test that names it has passed."""
        text = '''class A(unittest.TestCase):
    """G2 and G5"""
    def test_a(self):
        pass

    def test_b(self):
        """G7"""
        self.fail()

    @unittest.skip("later")
    def test_c(self):
        """G8"""


class B(unittest.TestCase):
    def test_a(self):
        """G9"""'''
        (self.place / "test_x.py").write_text(f"import unittest\n\n\n{text}\n", encoding="utf-8")
        with mock.patch.object(run_on_copy, "copy_to", side_effect=self.copy_with(self.place / "test_x.py")):
            result = run_on_copy.run(only=["test_x"], checks=True)
        self.assertEqual(result["checks"], {"G2": [1, 3], "G5": [1, 3], "G7": [0, 1], "G8": [0, 1], "G9": [1, 1]})
        self.assertNotIn("checks", self.with_file(text, only=("test_x",)))

    def test_a_check_in_a_file_that_did_not_start_has_not_passed(self):
        (self.place / "test_x.py").write_text('import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        """G2"""\n\n\nraise KeyError(1)\n', encoding="utf-8")
        with mock.patch.object(run_on_copy, "copy_to", side_effect=self.copy_with(self.place / "test_x.py")):
            self.assertEqual(run_on_copy.run(only=["test_x"], checks=True)["checks"], {"G2": [0, 1]})

    def test_no_password_and_no_real_data_is_copied(self):
        copy = run_on_copy.copy_to(self.place)
        self.assertFalse((copy / "app-data").exists())
        self.assertEqual([file for file in self.place.rglob("*") if "final" in file.name.lower()], [])


if __name__ == "__main__":
    unittest.main()
