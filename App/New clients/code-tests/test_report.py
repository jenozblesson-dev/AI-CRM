"""The whole run and its report, with a copy of 10 practice applications and 10 practice replies in the shape of the one-time set."""
import io
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

import pypdf
from helpers import AppTest, no_model, unittest
from rehearsal import AllRight, final_shape, rehearse

from app import fixedchecks, fixedparts, main, report, reportpdf, sets, testruns

FIRST = "The CRM and the AML agent were stand-ins in this test. The result is for this tool on its own. It has not been tested together with them."
ALL_RIGHT = {"checks": {number: [2, 2] for number, _, _ in fixedchecks.listed()}, "files": {"test_sign_in": [14, 14]}}


class TheFinalTest(unittest.TestCase):
    """One whole run, and then each test looks at it."""

    @classmethod
    def setUpClass(cls):
        folder = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.place, cls.before = final_shape(folder), sets.registers.FILE
        cls.runs = testruns.TestRuns(folder / "test-runs", make=main.everything)
        cls.runs.in_background, cls.runs.final_set, cls.runs.run_checks = False, cls.place, lambda: ALL_RIGHT
        cls.runs.version, cls.runs.is_there = lambda: "abc1234", lambda: True
        cls.asked = AllRight(cls.runs, cls.place, stops_after=3)
        cls.runs.ask = cls.asked
        with mock.patch.object(testruns.model, "ask", cls.asked):  # as if this were the real model
            cls.runs.start("final")
            cls.stopped = cls.runs.final_run()
            cls.asked.stops_after = None
            cls.screen = testruns.command(["final"], cls.runs)
        cls.run_ = cls.runs.final_run()
        cls.words = "\n".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(reportpdf.pdf(cls.run_))).pages)

    def of(self, name):
        return next(one for one in self.run_["sets"] if one["set"] == name)

    def test_a_stopped_final_test_goes_on_after_the_last_item(self):
        self.assertEqual((len(self.stopped["marks"]), self.stopped["ended"]), (3, False))
        self.assertIn("Ollama does not answer", self.stopped["error"])
        self.assertEqual((self.run_["ended"], self.run_["error"], len(self.runs.names())), (True, None, 1))
        self.assertEqual(len({(one["set"], one["no"]) for one in self.run_["marks"]}), len(self.run_["marks"]))

    def test_every_part_is_read_and_has_its_pass_mark(self):
        self.assertEqual([(one["set"], one["right"], one["of"], one["set_size"], one["target"], one["passed"]) for one in self.run_["sets"]],
                         [(testruns.F_FORMS, 10, 10, 10, 9, True), (testruns.F_PREPARED, None, 3, 3, None, None), (testruns.F_APPLICATIONS, 10, 10, 10, 10, True), (testruns.F_AFTER, 10, 10, 10, 10, True), (testruns.CHECKS, 69, 69, 69, 69, True)])

    def test_the_eleven_facts_name_no_model_where_none_was_asked(self):
        self.assertEqual([(self.of(name)["model"], self.of(name)["pretend"]) for name in (testruns.F_FORMS, testruns.F_AFTER, testruns.CHECKS)], [("gemma4:e4b", False), ("None, only fixed rules", False), ("None, only fixed rules", False)])

    def test_who_needed_nobody(self):
        self.assertEqual((self.of(testruns.F_APPLICATIONS)["nobody"], self.of(testruns.F_APPLICATIONS)["read"]), ([2, 2], 6))

    def test_it_runs_only_once(self):
        with self.assertRaisesRegex(ValueError, "already run"):
            self.runs.start("final")

    def test_the_first_lines_name_the_stand_ins_and_what_waits(self):
        text, waiting = report.parts(self.run_)[:2]
        self.assertEqual(text, (report.WORDS, FIRST))
        self.assertEqual([row[0] for row in waiting[2]], ["G28", "G11", "G10", "G9", "G46", "G49", "G64", "G66", "PAG-06, PAG-07", "ACC-01 to ACC-03"])
        self.assertEqual({row[2] for row in waiting[2]}, {report.Strong("Not tested yet")})
        self.assertLess(self.words.index("were stand-ins in this test"), self.words.index("One-time test of version 1"))

    def test_a_check_that_waits_is_nowhere_a_pass(self):
        [checks] = [part[2] for part in report.parts(self.run_) if part[0] == report.TABLE and part[3] == "The fixed checks"]
        results = {row[0]: getattr(row[4], "words", row[4]) for row in checks}
        self.assertEqual({no for no, words in results.items() if words == "Not tested yet"}, {"G9", "G10", "G11", "G28", "G46", "G49", "G64", "G66"})
        self.assertEqual((results["G1"], results["G2"], len(results)), ("Not run", "Pass", 78))

    def test_the_facts_above_the_table(self):
        facts = dict(next(part[1] for part in report.parts(self.run_) if part[0] == report.FACTS))
        self.assertTrue(facts["One-time test of version 1"].startswith("Every pass mark was reached, for this tool on its own. A person must still read"))
        self.assertEqual({name: facts[name] for name in facts if "Must be 0" in facts[name]},
                         {"Wrong values from a scan, used without a person": "0. Must be 0"} | dict.fromkeys(fixedparts.MUST_BE_0, "0. Must be 0")
                         | {"AML information shown to someone who may not see it": "0 of the 10 fixed checks about this failed. Must be 0. The Ask box is not tested yet"})
        self.assertEqual(facts["Applications that needed nobody in New Business"], "2 of the 2 that can. A person reads each reply with a text, and 6 applications are completed by one. No pass mark, because asking a person too often is safe")

    def test_the_pdf_holds_the_whole_report(self):
        for words in ("Test report", "gemma4:e4b", "10 of 10. Pass mark: 9 of 10. Passed", "Not tested yet", "For a person to read", "The fixed checks", "G78", "Page 2", "Made-up company and data"):
            self.assertIn(words, self.words)

    def test_the_screen_says_nothing_about_an_item(self):
        self.assertIn("Ended", self.screen)
        self.assertNotRegex(self.screen, r"PA-\d|R\d\d|Lindqvist")

    def test_it_says_near_the_top_who_signs_people_in(self):
        words = [part[1] for part in report.parts(self.run_) if part[0] == report.WORDS]
        self.assertEqual(words[1], "Staff sign in to the CRM. This part has no accounts and no passwords of its own, so this test says nothing about them.")

    def test_it_says_which_marking_changed_with_the_day_and_the_reason(self):
        words = " ".join(self.words.split())
        for said in ("The marking changed on 28 December 2026", '"Phone the AML team"', 'expects "Being checked"', "before that it was \"Needs New Business\"", "Reason:", "The answer sheets themselves were not changed"):
            self.assertIn(said, words)
        self.assertLess(words.index("The marking changed"), words.index("One-time test of version 1"))

    def test_a_run_without_applications_says_nothing_about_that_marking(self):
        run = self.run_ | {"final": False, "sets": [one for one in self.run_["sets"] if one["set"] == testruns.F_FORMS], "marks": []}
        self.assertNotIn((report.WORDS, report.MARKING), report.parts(run))

    def test_the_report_names_the_version(self):
        self.assertRegex(self.words, r"Version of the tool\s+abc1234")

    def test_it_does_not_go_on_with_another_version(self):
        self.runs.version = lambda: "def5678"
        self.addCleanup(setattr, self.runs, "version", lambda: "abc1234")
        with mock.patch.object(self.runs, "final_run", return_value=self.stopped), self.assertRaisesRegex(ValueError, "another version of the tool"):
            self.runs.start("final")

    def test_the_registers_of_the_tool_are_back(self):
        self.assertEqual(sets.registers.FILE, self.before)
        self.assertEqual([one.name for one in (self.runs.folder / "copies").iterdir()], [])

    def test_a_failed_half_of_a_waiting_check_fails_the_version(self):
        """C52"""
        run = json.loads(json.dumps(self.run_))
        run["marks"] = [one for one in run["marks"] if one["set"] != testruns.CHECKS] + fixedchecks.marks(ALL_RIGHT | {"checks": ALL_RIGHT["checks"] | {"G9": [1, 2]}}, testruns.CHECKS)
        run["sets"] = testruns.results(run)
        shown = report.parts(run)
        facts = dict(next(part[1] for part in shown if part[0] == report.FACTS))
        self.assertEqual((facts["One-time test of version 1"], facts[testruns.CHECKS]), ("Not passed", "69 of 70. Pass mark: 70 of 70. Not passed"))
        self.assertTrue(facts["AML information shown to someone who may not see it"].startswith("1 of the 11 fixed checks"))
        rows = [row for part in shown if part[0] == report.TABLE and part[3] in ("Not tested yet", "The fixed checks") for row in part[2] if row[0] == "G9"]
        self.assertEqual([report.Strong("Fail") in row for row in rows], [True, True])
        self.assertIn(True, [run_set["finished"] for run_set in run["sets"] if run_set["set"] == testruns.CHECKS])

    def test_one_broken_line_fails_the_version(self):
        run = json.loads(json.dumps(self.run_))
        next(one for one in run["marks"] if one["set"] == testruns.F_AFTER)["broken"] = [fixedparts.ALONE]
        run["sets"] = testruns.results(run)
        facts = dict(next(part[1] for part in report.parts(run) if part[0] == report.FACTS))
        self.assertEqual((facts["One-time test of version 1"], facts[fixedparts.ALONE]), ("Not passed", "1. Must be 0"))


class TheRehearsal(AppTest):
    def test_it_leaves_the_one_real_run_unused(self):
        """The whole program with practice files, and nothing of it is a score."""
        runs = self.parts.runs
        screen, file = rehearse(self.folder / "rehearsals", True, lambda: ALL_RIGHT)
        words = "\n".join(page.extract_text() for page in pypdf.PdfReader(file).pages)
        self.assertIn("Ended", screen)
        self.assertLess(words.index("This is a rehearsal with practice files"), words.index("were stand-ins in this test"))
        self.assertIn("Rehearsal, not a score", words)
        self.assertNotIn("One-time test of version 1", words)
        self.assertEqual((runs.names(), runs.final_run(), runs.final_set), ([], None, sets.FINAL))
        self.assertNotIn("rehearsal", self.sign_in("headnewbusiness").get("/tests").text.lower())


class StartingARun(AppTest):
    def test_the_final_test_needs_one_version_without_a_change(self):
        self.parts.runs.final_set = final_shape(self.new_folder())
        for version in None, "abc1234" + testruns.CHANGED:
            self.parts.runs.version = lambda version=version: version
            with self.assertRaisesRegex(ValueError, "one version in the repository"):
                self.parts.runs.start("final")
        self.assertEqual(self.parts.runs.names(), [])

    def test_a_set_with_a_wrong_form_is_not_run_and_nothing_of_it_is_named(self):
        place = final_shape(self.new_folder())
        self.parts.runs.final_set, self.parts.runs.version = place, lambda: "abc1234"
        self.assertEqual(testruns.command(["check-final"], self.parts.runs), "The one-time set has the right form. Nothing was run.")
        (place.folder / "replies" / "R13.eml").unlink()
        self.assertEqual(testruns.command(["check-final"], self.parts.runs), "An email is missing")
        with self.assertRaisesRegex(ValueError, "so nothing was run. An email is missing$"):
            self.parts.runs.start("final")
        self.assertEqual(self.parts.runs.names(), [])
        (place.folder / "crm.json").write_text("{'PA-01'}", encoding="utf-8")
        self.assertEqual(testruns.command(["check-final"], self.parts.runs), "The set cannot be read: JSONDecodeError")

    def new_folder(self):
        folder = self.folder / "set"
        folder.mkdir()
        return folder

    def test_a_copy_without_the_repository_knows_its_version(self):
        project = self.folder / "copy" / "Project 5"
        project.mkdir(parents=True)
        (project.parent / "copy.json").write_text('{"tool": "Onboarding", "version": "abc1234", "updated": "2026-12-26"}', encoding="utf-8")
        with mock.patch.object(testruns, "PROJECT", project):
            self.assertEqual(testruns.version(), "abc1234")

    def test_no_final_set_no_final_test(self):
        self.parts.runs.final_set = sets.replace(sets.FINAL, folder=self.folder)
        with self.assertRaisesRegex(ValueError, "The one-time set is not here"):
            testruns.command(["final"], self.parts.runs)
        self.assertEqual(self.parts.runs.names(), [])

    def test_the_final_test_has_no_button_and_does_not_start_from_the_page(self):
        browser = self.sign_in("headnewbusiness")
        self.assertNotIn('value="final"', browser.get("/tests").text)
        browser.post("/tests", data={"what": "final"})
        self.assertEqual(self.parts.runs.names(), [])

    def test_the_final_test_takes_no_single_items(self):
        with self.assertRaisesRegex(ValueError, "whole set"):
            testruns.command(["final", "FA-01"], self.parts.runs)

    def test_the_fixed_checks_from_the_page_and_their_pdf(self):
        self.parts.runs.run_checks = lambda: ALL_RIGHT | {"checks": ALL_RIGHT["checks"] | {"G17": [1, 2]}}
        browser = self.sign_in("headnewbusiness")
        browser.post("/tests", data={"what": "checks"})
        page = browser.get("/tests").text
        for words in ("68 of 69. Pass mark: 69 of 69. Not passed", "1 of 2 code tests passed", "1 of the 10 fixed checks about this failed", "Not tested yet", FIRST):
            self.assertIn(words, page)
        [name] = self.parts.runs.names()
        got = browser.get("/tests/report.pdf", params={"run": name})
        self.assertEqual((got.headers["content-type"], got.content[:5]), ("application/pdf", b"%PDF-"))
        self.assertEqual(browser.get("/tests/report.pdf", params={"run": "../../accounts"}).status_code, 404)
        self.assertEqual(self.sign_in("newbusiness").get("/tests/report.pdf", params={"run": name}).status_code, 404)

    def test_the_fixed_rules_need_no_model(self):
        self.parts.runs.ask = no_model
        with mock.patch.object(fixedparts, "applications", return_value=[]), mock.patch.object(testruns, "practice_replies", lambda place: [one for one in sets.practice_replies(place) if one["no"] == "R09"]):
            self.parts.runs.start("fixed")
        run = self.parts.runs.load(self.parts.runs.names()[0])
        self.assertEqual([(one["set"], one["right"], one["of"], one["passed"], one["pretend"]) for one in run["sets"]], [(testruns.AFTER, 1, 1, None, False)])

    def test_a_check_that_could_not_run_stops_with_its_reason(self):
        with mock.patch.object(fixedchecks, "COMMAND", Path(sys.prefix) / "nothing.py"), self.assertRaisesRegex(RuntimeError, "The code tests did not end"):
            fixedchecks.run()


if __name__ == "__main__":
    unittest.main()
