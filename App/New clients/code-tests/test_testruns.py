"""the Tests page."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest.mock
from datetime import datetime
from pathlib import Path

import run_on_copy
from helpers import PROJECT, AppTest, unittest
from pretend_model import PretendModel
from test_form import right_answers

from app import main, sets, steps, testruns

RIGHT = right_answers()


class TestsPage(AppTest):
    def run_with(self, *forms, **mistakes):
        """Each form is read by a pretend model that knows the right answers of that form, with these mistakes."""
        answers = [PretendModel(RIGHT[no] | mistakes) for no in forms]
        self.parts.runs.only = forms
        self.parts.runs.ask = lambda messages, schema: answers[len(self.parts.runs.load(self.parts.runs.names()[0])["marks"])](messages, schema)
        browser = self.sign_in("headnewbusiness")
        browser.post("/tests")
        return self.parts.runs.load(self.parts.runs.names()[0]), browser.get("/tests").text

    def test_the_report_shows_expected_actual_and_result(self):
        run, page = self.run_with("PA-01", "PA-03")
        self.assertEqual([testruns.is_right(one) for one in run["marks"]], [True, True])
        for words in ("2 of 2. Pass mark: 24 of 26. Not the whole set, so neither passed nor failed", "gemma4:e4b", "Expected", "What the tool did", "Pass", "seconds in the middle"):
            self.assertIn(words, page)

    def test_a_value_that_went_to_a_person_is_not_right_and_not_wrong(self):
        run, page = self.run_with("PA-01", first_amount=6000)
        [score] = run["sets"]
        self.assertEqual((score["right"], score["to_person"], score["wrong"]), (0, 1, 0))
        self.assertIn("AI model: 6,000. Second tool: 5,000", page)

    def test_forms_with_text_and_scans_stand_on_separate_lines(self):
        """Code shows the model the boxes only on a form with real text."""
        run, page = self.run_with("PA-01", "PA-02", "PA-03", first_amount=6000)
        self.assertEqual([(one["with_text"], one["scans"]) for one in run["sets"]], [([0, 2], [0, 1])])
        for name, score in ("Of these, forms with real text", "0 of 2"), ("Of these, scans", "0 of 1"):
            self.assertRegex(page, f"{name}</[^>]+>\\s*<[^>]+>{score}")

    def test_no_report_holds_a_national_insurance_number(self):
        self.run_with("PA-01")
        self.run_with("PA-01", ni_number="QQ 99 88 77 A")
        self.assertNotIn("QQ", "".join(file.read_text(encoding="utf-8") for file in self.parts.runs.folder.iterdir()))

    def test_a_stopped_model_ends_the_run_with_a_clear_message(self):
        self.parts.runs.only = ("PA-01",)
        browser = self.sign_in("headnewbusiness")
        browser.post("/tests")
        self.assertIn("Ollama does not answer", browser.get("/tests").text)

    def test_only_the_head_of_new_business_opens_the_page(self):
        for name in ("newbusiness", "service", "headcompliance", "admin"):
            self.assertEqual((self.sign_in(name).get("/tests").status_code, self.sign_in(name).post("/tests").status_code), (404, 404), name)

    def test_there_are_26_practice_forms_and_6_scans_of_the_crm(self):
        forms = testruns.practice_forms()
        self.assertEqual([sum(one["set"] == name for one in forms) for name in (testruns.FORMS, testruns.SCANS)], [26, 6])
        self.assertTrue(all(one["file"].exists() for one in forms))

    def test_only_one_file_names_the_tests_folder(self):
        for file in (PROJECT / "app").glob("*.py"):
            if file.name != "sets.py":
                self.assertNotRegex(file.read_text(encoding="utf-8"), r"practice-(answers|crm)|[\"']tests[\"']", file.name)

    def test_an_account_opens_without_the_tests_folder(self):
        """G30: in a copy of the tool without this folder, a program of its own handles PA-01."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
            project, data = run_on_copy.copy_to(Path(place)), Path(place) / "data"
            parts = main.everything(data)
            sets.add_one(parts.crm, parts.aml, "PA-01")
            (Path(place) / "right.json").write_text(json.dumps(RIGHT["PA-01"]), encoding="utf-8")
            shutil.copyfile(PROJECT / "code-tests" / "pretend_model.py", Path(place) / "pretend_model.py")
            shutil.rmtree(project / "tests")
            program = """import json, sys
from pathlib import Path
place = Path(sys.argv[1])
sys.path[:0] = [sys.argv[2], str(place)]
from app import main, steps
from pretend_model import PretendModel
parts = main.everything(place / "data")
parts.ask = PretendModel(json.loads((place / "right.json").read_text(encoding="utf-8")))
steps.run_once(parts)
print([row["stage"] for row in parts.database.rows("applications") if row["client_id"] == "FW3001"])
"""
            ended = subprocess.run([sys.executable, "-c", program, place, project], cwd=place, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((ended.stdout.strip(), ended.returncode), ("['Open']", 0), ended.stderr[-2000:])

    def test_a_run_touches_no_real_application(self):
        steps.run_once(self.parts)
        everything = lambda: {part: self.parts.database.rows(part) for part in self.parts.database.fields.parts}  # noqa: E731
        before = everything()
        self.run_with("PA-01")
        self.assertEqual(everything(), before)  # only the record says who started it


FIRST_LINE = "Sorting replies with the AI model: not in version 1. It got 10 and 11 of 20 in practice, and 18 were needed. A person reads every reply that has a text."


def prepares(messages, schema):
    """A new address for each change, and no answer to a question."""
    if "changes" in schema["required"]:
        return json.dumps({"changes": [{"detail": "Address", "person": "Maya Lindqvist-Barr", "value": "5 Tanner Street, Stonewick, SV2 6HB"}]})
    return json.dumps({"section": None, "line": "", "answer": None})


class PreparedAnswersAndDetails(AppTest):
    """In version 1 a person ticks the kinds of a reply. What the AI model prepares after that has no pass mark, and a person reads it."""

    def run_all(self):
        self.parts.runs.ask, browser = prepares, self.sign_in("headnewbusiness")
        browser.post("/tests", data={"what": "prepared"})
        return self.parts.runs.load(self.parts.runs.names()[0]), browser.get("/tests").text

    def test_the_report_says_first_that_the_ai_does_not_sort(self):
        _, page = self.run_all()
        self.assertTrue(page.partition("<h2>Report</h2>")[2].strip().startswith(f"<p>{FIRST_LINE}</p>"))

    def test_only_the_replies_with_something_to_prepare_are_read(self):
        run, page = self.run_all()
        self.assertEqual([one["no"] for one in run["marks"]], ["R11", "R12", "R13", "R14", "R15", "R20"])
        self.assertEqual([(one["set"], one["right"], one["of"], one["target"], one["passed"], one["finished"]) for one in run["sets"]], [(testruns.PREPARED, None, 6, None, None, True)])
        self.assertIn("6 of 6 replies. No pass mark, a person reads them below", page)
        self.assertNotIn("<strong>Fail</strong>", page)

    def test_the_prepared_words_stand_beside_the_email_and_what_is_right(self):
        run, page = self.run_all()
        for words in ("We do not give personal advice. The three options are Steady, Balanced and Growth.", "No answer was prepared", "Address, Maya Lindqvist-Barr: 5 Tanner Street, Stonewick, SV2 6HB",
                      "We aim to open a complete application within 5 working days. (document 09)", "Which one would you pick for me, Balanced or Growth?"):
            self.assertIn(words, page)

    def why(self, no, ask):
        """Why nothing was prepared for this practice reply."""
        [one] = [one for one in testruns.practice_replies() if one["no"] == no]
        return [part["why"] for part in testruns.prepare(one, lambda messages, schema: ask)["to_read"]]

    def test_the_report_says_why_no_answer_was_prepared(self):
        line = "The aim is to open a complete application within 5 working days."
        place = 2 + next(place for place, one in enumerate(testruns.answers.documents.for_client({"product": "Personal Pension", "client_type": "Individual"})) if line in one.text)
        for answer, why in (({"section": None, "line": "", "answer": None}, "The AI model gave no answer."), ({"section": None, "line": line, "answer": "5 days"}, "The AI model named no section."),
                            ({"section": place, "line": "It takes 3 days.", "answer": "Soon."}, "This line is not in the section that the AI model named: It takes 3 days."),
                            ({"section": place, "line": line, "answer": "Within 12 days."}, "This number is not in the section or in the email: 12"),
                            ({"section": place, "line": line, "answer": "After screening."}, "These words are only for staff: screening"), ("", "The AI model gave no complete answer.")):
            self.assertEqual(self.why("R12", json.dumps(answer)), [why])
        self.assertEqual(self.why("R12", json.dumps({"section": place, "line": line, "answer": "Within 5 working days."})), [""])

    def test_the_report_says_why_no_new_detail_was_found(self):
        address, maya = "5 Tanner Street, Stonewick, SV2 6HB", "Maya Lindqvist-Barr"
        for detail, person, value, why in (("Address", maya, address, ""), ("Address", None, address, "Address: the AI model named no person."), ("Address", maya, "9 Mill Lane", "Address: not in the email in these words: 9 Mill Lane"),
                                           ("Phone number", None, "Hugo", "Phone number: this does not look like one: Hugo"), ("Something else", None, "Hugo", "The AI model said that it is something else: Hugo"),
                                           ("Full name", maya, "Hugo", "Full name: not new: Hugo")):
            self.assertEqual(self.why("R15", json.dumps({"changes": [{"detail": detail, "person": person, "value": value}]})), [why])
        self.assertEqual((self.why("R15", '{"changes": []}'), self.why("R15", "x")), (["The AI model gave no new detail."], ["The AI model gave no complete answer."]))

    def test_the_reason_stands_in_the_report(self):
        _, page = self.run_all()
        self.assertIn("The AI model gave no answer.", page)

    def test_there_are_20_practice_replies(self):
        self.assertEqual(len(testruns.practice_replies()), 20)


class WhatIsSaved(AppTest):
    """TST-05 and G52: "passed" is never said too early."""

    def forms(self, wrong_from_scans=0, right=26, scans=6, forms=26, ended=True, pretend=False):
        """A finished run of the forms, without reading them again."""
        good, bad = [{"state": testruns.RIGHT}], [{"state": testruns.WRONG}]
        marks = [{"no": f"PA-{number}", "set": testruns.FORMS, "scan": False, "parts": good if number < right else bad, "seconds": 1} for number in range(forms)]
        marks += [{"no": f"P{number}", "set": testruns.SCANS, "scan": True, "parts": bad if number < wrong_from_scans else good, "seconds": 1} for number in range(scans)]
        return {one["set"]: one for one in testruns.results({"marks": marks, "ended": ended, "pretend": pretend, "model": "m", "rules_version": "r", "date": "d"})}

    def test_all_that_must_be_saved(self):
        saved = self.forms()[testruns.FORMS]
        self.assertEqual({key: saved[key] for key in ("set", "set_size", "right", "of", "target", "model", "rules_version", "date", "pretend", "finished", "passed")},
                         {"set": testruns.FORMS, "set_size": 26, "right": 26, "of": 26, "target": 24, "model": "m", "rules_version": "r", "date": "d", "pretend": False, "finished": True, "passed": True})

    def test_the_date_is_the_real_one(self):
        self.parts.runs.ask = prepares
        self.parts.runs.start("prepared")
        [saved] = self.parts.runs.load(self.parts.runs.names()[0])["sets"]
        self.assertEqual((saved["model"], saved["rules_version"], saved["pretend"]), ("gemma4:e4b", testruns.rules.version(), True))
        self.assertLess(abs((datetime.now().astimezone() - datetime.fromisoformat(saved["date"])).total_seconds()), 60)

    def test_a_pretend_model_never_passes(self):
        self.assertEqual(self.forms(pretend=True)[testruns.FORMS]["passed"], False)

    def test_only_some_items_neither_pass_nor_fail(self):
        saved = self.forms(forms=25)[testruns.FORMS]
        self.assertEqual((saved["of"], saved["set_size"], saved["finished"], saved["passed"]), (25, 26, False, None))

    def test_a_stopped_run_never_passes(self):
        self.assertEqual([self.forms(ended=False, forms=number)[testruns.FORMS]["passed"] for number in (20, 25)], [None, None])

    def test_a_model_that_stops_ends_the_run_and_keeps_what_was_read(self):
        asked = []

        def stops(messages, schema):
            asked.append(1)
            if len(asked) > 4:
                raise testruns.model.ModelStopped
            return prepares(messages, schema)

        self.parts.runs.ask = stops
        self.parts.runs.start("prepared")
        run = self.parts.runs.load(self.parts.runs.names()[0])
        self.assertTrue(run["marks"] and len(run["marks"]) < 6)
        self.assertEqual((run["ended"], run["sets"][0]["finished"]), (False, False))

    def test_one_wrong_value_from_a_scan_is_enough_to_fail(self):
        self.assertEqual([self.forms(wrong)[testruns.FORMS]["passed"] for wrong in (0, 1)], [True, False])

    def test_the_forms_do_not_pass_before_the_scans_were_read(self):
        self.assertIsNone(self.forms(scans=5)[testruns.FORMS]["passed"])
        self.assertEqual(self.forms(wrong_from_scans=1, scans=5)[testruns.FORMS]["passed"], False)

    def test_24_of_26_forms(self):
        self.assertEqual([self.forms(right=right)[testruns.FORMS]["passed"] for right in (24, 23)], [True, False])

    def test_the_scans_of_the_crm_have_no_pass_mark(self):
        saved = self.forms()[testruns.SCANS]
        self.assertEqual((saved["target"], saved["passed"], saved["right"], saved["of"]), (None, None, 6, 6))


if __name__ == "__main__":
    unittest.main()
