"""The Tests page runs the practice questions and makes the report."""
import unittest
from unittest import mock

import openpyxl
from helpers import PROJECT, AppTest, PretendModel
from right_notes import RightNotes, _task
from right_papers import RightReader
from right_plans import FRESH_PLANS, MORE_PLANS, NEW_PLANS, PLANS, plan

from app import rules, saving, testruns


def questions():
    rows = openpyxl.load_workbook(PROJECT / "tests" / "practice-answers.xlsx")["Questions"].iter_rows(min_row=2, values_only=True)
    return {row[0]: row[2] for row in rows}


class TestRunsTest(AppTest):
    def run_with(self, plans):
        asked = questions()
        self.parts.asker.model.send = PretendModel({asked[number]: prepared for number, prepared in plans.items()})
        self.parts.test_runs.in_background = False
        self.leader = self.sign_in("teamleader")
        return self.leader.post("/tests", data={"part": "Questions about client records"}).text

    def test_all_30_questions_can_be_answered_with_the_right_plans(self):
        """This measures the search and the marking, and not the AI model."""
        page = self.run_with(PLANS)
        self.assertIn("30 of 30", page)
        self.assertNotIn("Fail", page)

    def test_the_three_sets_of_12_can_be_answered_with_the_right_plans(self):
        self.parts.test_runs.in_background = False
        leader = self.sign_in("teamleader")
        for part, plans in ((testruns.MORE, MORE_PLANS), (testruns.NEW, NEW_PLANS), (testruns.FRESH, FRESH_PLANS)):
            asked = {one["No."]: one["Question"] for one in testruns.questions(part)}
            self.parts.asker.model.send = PretendModel({asked[number]: prepared for number, prepared in plans.items()})
            self.parts.test_runs.start(part)
            name = self.parts.test_runs.names()[0]
            self.assertEqual([mark["no"] for mark in self.parts.test_runs.load(name)["marks"] if not mark["right"]], [], part)
            self.parts.test_runs.folder.joinpath(f"{name}.json").unlink()
        self.assertIn("Ask 12 fresh questions", leader.get("/tests").text)

    def test_a_wrong_reading_that_is_not_stored_is_not_saved_alone(self):
        """The two readings differ, so the detail stays empty. The paper is wrong, but nothing wrong was saved."""
        runs = self.parts.test_runs
        runs.in_background = False
        for number, changes, alone, wrong_alone in (("P04", {"prefers": "Letter"}, True, False), ("P04", {"phone": "07700 900399"}, True, False), ("P04", {"job": "United Kingdom"}, True, False),  # these words stand on the form, but at another label
                                                    ("P01", {"job": "United Kingdom"}, True, True)):  # in a PDF with text, the whole text counts
            runs.only = [number]
            self.parts.asker.model.send = RightReader(number, **changes)
            with mock.patch.object(saving, "PICTURES_ALONE", True):  # P04 is a scan
                runs.start(testruns.PAPERS)
            mark, = self.last()["marks"]
            self.assertEqual((mark["right"], mark["alone"], mark["wrong_alone"]), (False, alone, wrong_alone), changes)
            runs.folder.joinpath(f"{runs.names()[0]}.json").unlink()

    def test_a_wrong_reason_or_sign_of_a_note_is_no_wrong_detail(self):
        """Section 10, version 1.35: a wrong date or a task that the text does not hold is a wrong detail. A wrong reason or sign, and a task that is not there, only make the note not right."""
        runs = self.parts.test_runs
        runs.in_background, runs.only = False, ["N18"]
        leader = self.sign_in("teamleader")
        for changes, wrong_alone, judged in (({"reason": "Complaint"}, False, True), ({"tasks": []}, False, False), ({"complaint": True}, False, True),
                                             ({"tasks": [_task("ring her mon 11th to check it came", "Call her", "mon 11th"), _task("sent form", "Send her the form", "")]}, True, False)):
            self.parts.asker.model.send = RightNotes(N18=changes)
            with self.subTest(changes), mock.patch.object(runs, "_would_save_alone", lambda read: True):
                runs.start(testruns.NOTES)
                mark, = self.last()["marks"]
                self.assertEqual((mark["right"], mark["wrong_alone"], mark["wrong_judgement_alone"]), (False, wrong_alone, judged), mark["ours"])
                self.assertIn("Saved alone with a wrong reason or sign", leader.get(f"/tests?run={runs.names()[0]}").text)
                runs.folder.joinpath(f"{runs.names()[0]}.json").unlink()

    def test_the_report_says_if_a_fixed_rule_gave_the_answer(self):
        runs = self.parts.test_runs
        runs.in_background, asked = False, {one["No."]: one["Question"] for one in testruns.questions(testruns.NEW)}
        self.parts.asker.model.send = PretendModel({asked[number]: prepared for number, prepared in NEW_PLANS.items()})
        leader = self.sign_in("teamleader")
        runs.start(testruns.NEW)
        by = {mark["no"]: mark["by"] for mark in self.last()["marks"]}
        self.assertEqual((by["V01"], by["V12"]), (testruns.BY_PLAN, testruns.BY_RULE))
        rules = sum(one == testruns.BY_RULE for one in by.values())
        page = leader.get(f"/tests?run={runs.names()[0]}").text
        self.assertIn(f"{rules} of {rules} right", page)
        self.assertIn(f"{12 - rules} of {12 - rules} right", page)

    def test_a_task_that_asks_for_something_on_the_paper_is_counted(self):
        runs = self.parts.test_runs
        runs.in_background, runs.only, real = False, ["P01"], runs.reader.read
        self.parts.asker.model.send = RightReader("P01")

        def read(pages, is_email=False):
            found = real(pages, is_email)
            found.values = [one for one in found.values if one.key != "phone"]
            found.empty.append([None, "phone"])
            return found
        with mock.patch.object(runs.reader, "read", read):
            runs.start(testruns.PAPERS)
        mark, = self.last()["marks"]
        self.assertEqual((mark["right"], mark["wrong_alone"], mark["asks_for_nothing"]), (False, False, 1))

    def paper(self, number, **changes):
        runs = self.parts.test_runs
        runs.in_background, runs.only = False, [number]
        self.parts.asker.model.send = RightReader(number, **changes)
        runs.start(testruns.PAPERS)
        mark, = self.last()["marks"]
        return mark

    def test_the_two_figures_for_the_papers(self):
        """Section 10: (a) what the model read right, and (b) what needs no person."""
        mark = self.paper("P14", date_of_birth="17 January 1996")  # the second tool has it right, and that does not help the model
        self.assertEqual((mark["right"], mark["to_choose"], mark["second_right"], mark["alone"], mark["wrong_alone"]), (False, 1, 1, False, False))
        page = self.sign_in("teamleader").get("/tests").text
        self.assertIn("The reading of the second tool was right for 1 of them", page)
        self.assertIn("Papers that need no person", page)
        mark = self.paper("P28")  # the second tool misreads the handwriting, and the model is right
        self.assertEqual((mark["right"], mark["to_choose"], mark["second_right"], mark["alone"]), (True, 1, 0, False))

    def test_a_type_that_only_the_rule_found_does_not_count_as_read(self):
        mark = self.paper("P22", type="Something else")
        self.assertEqual((mark["right"], mark["only_the_rule"], mark["alone"], mark["wrong_alone"]), (False, True, False, False))
        self.assertIn("only the words on the paper name it", mark["ours"])
        self.assertTrue(self.paper("P22")["right"])

    def last(self):
        runs = self.parts.test_runs
        return runs.load(runs.names()[0])

    def test_each_run_is_saved_with_its_facts(self):
        """TST-03 and F47."""
        self.run_with(PLANS)
        run = self.last()
        self.assertEqual({key: run[key] for key in ("test_set", "right", "of", "target", "set_size", "passed", "finished", "model", "rules_version", "pretend_model")},
                         {"test_set": "Questions", "right": 30, "of": 30, "target": 36, "set_size": 40, "passed": None, "finished": True, "model": "gemma4:e4b", "rules_version": rules.VERSION, "pretend_model": True})
        self.assertRegex(run["date"], r"^20\d\d-\d\d-\d\dT")
        self.assertIn("Neither reached nor missed: 30 of the 40 were asked", self.leader.get("/tests").text)

    def test_a_run_that_stopped_has_no_result(self):
        self.parts.asker.model.send = PretendModel(stopped=True)
        self.parts.test_runs.in_background = False
        self.parts.test_runs.start(testruns.ONLY_RECORDS)
        self.assertEqual((self.last()["finished"], self.last()["passed"]), (False, None))

    def test_the_whole_pass_mark_counts(self):
        good = {"right": True, "seconds": 1, "hidden": False}
        run = {"part": testruns.NOTES, "test_set": testruns.NOTES, "of": 20, "ended": True, "pretend_model": False, "marks": [good] * 18 + [good | {"right": False}] * 2}
        self.assertTrue(testruns.passed(run))
        self.assertFalse(testruns.passed(run | {"marks": [good] * 17 + [good | {"right": False}] * 3}))
        for broken in testruns.MUST_BE_NONE:
            self.assertFalse(testruns.passed(run | {"marks": [good] * 19 + [good | {broken: True}]}), broken)
        self.assertIs(testruns.passed(run | {"pretend_model": True}), False)
        self.assertIsNone(testruns.passed(run | {"of": 19}))  # only a part of the set
        self.assertIsNone(testruns.passed(run | {"ended": False}))
        self.assertIsNone(testruns.passed(run | {"test_set": testruns.NEW}))

    def test_a_wrong_reading_is_marked_as_a_fail(self):
        page = self.run_with(PLANS | {"Q10": plan("Contact", ("How", "is", "Phone"), do="Count"), "Q16": plan("Client", client="Viktor Dressen's"), "Q01": plan("Contact", client="Colin Strathdee")})
        self.assertIn("27 of 30", page)
        self.assertEqual(page.count("<strong>Fail</strong>"), 3)

    def test_the_report_names_the_model_the_times_and_the_pass_mark(self):
        page = self.run_with(PLANS)
        for text in ("gemma4:e4b", "Middle time", "Longest time", "at least 25 of 30", "Q30", "Expected", "What the CRM did", "Answers with something the person may not see", "0 of 4 such questions. It must be 0"):
            self.assertIn(text, page)

    def test_a_question_that_breaks_does_not_stop_the_run(self):
        plans = dict(PLANS)
        del plans["Q05"]  # the pretend model has no reply, and raises an error
        self.assertIn("29 of 30", self.run_with(plans))

    def test_when_the_model_is_not_running_the_run_stops_and_says_so(self):
        self.parts.asker.model.send = PretendModel(stopped=True)
        self.parts.test_runs.in_background = False
        page = self.sign_in("teamleader").post("/tests").text
        self.assertIn("The run stopped", page)
        self.assertNotIn("0 of 30", page)

    def test_only_the_team_leader_opens_the_tests_page(self):
        for name in ("service", "admin", "mlro"):
            browser = self.sign_in(name)
            self.assertEqual(browser.get("/tests").status_code, 404)
            self.assertEqual(browser.post("/tests").status_code, 404)
            self.assertNotIn('href="/tests"', browser.get("/").text)
        self.assertIn('href="/tests"', self.sign_in("teamleader").get("/").text)

    def test_a_run_leaves_no_questions_behind_and_stays_after_a_restart(self):
        self.run_with(PLANS)
        with self.parts.database.change() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM asked").fetchone()[0], 0)
        self.start()
        page = self.sign_in("teamleader").get("/tests").text
        self.assertIn("30 of 30", page)

    def run_papers(self, only, **changes):
        """The pretend model reads each paper perfectly, except for the changes. the second reading tool is real."""
        readers = {number: RightReader(number, **changes.get(number, {})) for number in only}
        self.parts.test_runs.in_background = False
        self.parts.test_runs.only = set(only)
        self.parts.test_runs.before_each = lambda number: setattr(self.parts.asker.model, "send", readers[number])
        return self.sign_in("teamleader").post("/tests", data={"part": "Papers"}).text

    def test_papers_are_marked_on_type_client_and_every_detail(self):
        page = self.run_papers(["P01", "P11", "P14", "P18", "P27"])
        self.assertIn("5 of 5", page)
        self.assertIn("Scans and photos fully right", page)
        self.assertIn("2 of 2", page)
        self.assertNotIn("<strong>Fail</strong>", page)

    def test_a_wrong_paper_is_a_fail_with_the_reason(self):
        page = self.run_papers(["P01", "P05", "P11", "P18", "P20"], P01={"amount": "5,000"}, P05={"main_contact": "Nora Whitlock"}, P11={"type": "Letter"}, P18={"company": None})
        self.assertIn("1 of 5", page)
        for words in ("Amount (pounds): 5,000 and not 45,000", "Main contact: Nora Whitlock and not empty", "Type: Letter and not Proof of address", "Company: not read"):
            self.assertIn(words, page)

    def test_a_test_run_keeps_no_paper(self):
        self.run_papers(["P11"])
        self.assertEqual(self.parts.intake.all(), [])


if __name__ == "__main__":
    unittest.main()
