"""TST-07 and TAK-11: a file that Windows refuses, or a program that is ended, says nothing about the tool. What really went wrong stays "Fail"."""
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import rehearsal
from helpers import PROJECT, unittest
from refused import refused
from test_checking import RIGHT, PretendModel
from test_papers import Papers, pdf

from app import files, fixedchecks, fixedparts, main, messages, report, sets, steps, testruns

ALL_RIGHT = {"checks": {number: [2, 2] for number, _, _ in fixedchecks.listed()}, "files": {"test_sign_in": [14, 14]}}
APPLICATIONS, REPLIES = ["PA-10", "PA-12", "PA-23"], ["R02", "R04"]  # a small one-time set, so that nine copies take little time


def small_set(folder):
    with mock.patch.object(rehearsal, "APPLICATIONS", APPLICATIONS), mock.patch.object(rehearsal, "REPLIES", REPLIES):
        return rehearsal.final_shape(folder)


def a_save(file):
    """Of a record that is already there. So the loop is at work, which catches the error of one client and goes on with the others."""
    return str(file).endswith(".new") and Path(str(file).removesuffix(".new")).exists()


def the_runs(folder, place):
    runs = testruns.TestRuns(folder, make=main.everything)
    runs.in_background, runs.rehearsal, runs.final_set, runs.run_checks = False, True, place, lambda: ALL_RIGHT
    runs.version = lambda: "abc1234"
    runs.ask = rehearsal.AllRight(runs, place)
    return runs


def small_numbers():
    """The sizes and pass marks of this small set."""
    sizes = {testruns.F_FORMS: 3, testruns.F_APPLICATIONS: 3, testruns.F_AFTER: 2}
    return mock.patch.multiple(testruns, ITEMS=testruns.ITEMS | sizes, TARGETS=testruns.TARGETS | sizes), mock.patch.object(sets, "problems_of", return_value=[])


class Copies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.place = small_set(Path(unittest.enterModuleContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))))

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.runs = the_runs(Path(folder.name) / "test-runs", self.place)
        self.done = []  # each item that was really worked on
        for small in small_numbers():
            small.start()
            self.addCleanup(small.stop)
        for part, name, words in ((testruns, "mark", lambda one, *_: one["no"]), (fixedparts, "applications", lambda *_: "all"), (fixedparts, "after_the_reply", lambda _, __, one, *___: one["no"])):
            real = getattr(part, name)
            self.count(part, name, real, words)
        self.runs.run_checks = lambda: self.done.append("checks") or ALL_RIGHT

    def count(self, part, name, real, words):
        def counted(*given):
            self.done.append(words(*given))
            return real(*given)
        counting = mock.patch.object(part, name, counted)
        counting.start()
        self.addCleanup(counting.stop)

    def start(self):
        """The same command. Gives the run and the facts of its report."""
        self.runs.start("final")
        run = self.runs.final_run()
        return run, self.facts(run)

    def facts(self, run):
        return dict(next(part[1] for part in report.parts(run) if part[0] == report.FACTS))

    def passed(self, run):
        """Without what only the real model can pass."""
        return [one["passed"] for one in run["sets"] if one["set"] in (testruns.F_APPLICATIONS, testruns.F_AFTER, testruns.CHECKS)]

    once = ["PA-10", "PA-12", "PA-23", "all", "R02", "R04", "checks"]

    def with_again(self, item):
        place = self.once.index(item)
        return self.once[:place] + [item] + self.once[place:]


class AFileIsRefused(Copies):
    """G80"""

    def test_1_for_3_seconds_nothing_changes(self):
        with refused(files.RECORD, 3, when=a_save) as played:
            run, facts = self.start()
        self.assertGreater(played.refused, 0)
        self.assertEqual((self.done, run["ended"], run["stops"], self.passed(run)), (self.once, True, [], [True] * 3))
        self.assertEqual(facts["Stops"], "The run did not stop.")

    def only_this_item_again(self, item, name, kind, **how):
        with refused(kind, **how) as played:
            run, facts = self.start()
        self.assertGreater(played.refused, 5)
        self.assertEqual((self.done, run["ended"], self.passed(run), len(run["stops"])), (self.with_again(item), True, [True] * 3, 1))
        self.assertEqual(len({(one["set"], one["no"]) for one in run["marks"]}), len(run["marks"]))
        self.assertRegex(facts["Stops"], rf"^The run stopped once\.\n.*\d\d:\d\d, at {name}: Windows refused {kind} for 10 seconds\. This item was done again once, from its start\.$")
        self.assertEqual([one.name for one in (self.runs.folder / "copies").iterdir()], [])
        return run

    def test_2_a_save_in_the_stand_in_for_the_crm(self):
        self.only_this_item_again("all", "the applications together", files.RECORD, when=a_save)

    def test_3_a_save_in_the_stand_in_for_the_aml_agent(self):
        self.only_this_item_again("all", "the applications together", files.OF_THE_AML_AGENT, when=a_save)

    def test_4_a_form_that_cannot_be_opened(self):
        run = self.only_this_item_again("PA-12", "form PA-12", files.PAPER, when=lambda file: "PA-12" in str(file))
        self.assertTrue(all(testruns.is_right(one) for one in run["marks"]))

    def test_5_the_file_of_the_results(self):
        """The item has its result, but the result cannot be saved."""
        def after_the_first_reply(file):
            return self.done[-1:] == ["R02"] and str(file).endswith(".new")
        self.only_this_item_again("R02", "reply R02", files.RESULTS, when=after_the_first_reply)

    def test_6_the_same_item_twice(self):
        with refused(files.RECORD, 100_000, when=a_save):
            run, facts = self.start()
        self.assertEqual((self.done, run["ended"], run["not_finished"]), (["PA-10", "PA-12", "PA-23", "all", "all"], False, True))
        self.assertEqual({one["passed"] for one in run["sets"]}, {None})
        self.assertTrue(facts["Rehearsal, not a score"].startswith("Not finished"))
        self.assertRegex(facts["Stops"], r"^The run stopped 2 times\.\n(?s:.*)done again once, from its start\.\n(?s:.*)It was the second stop at this item, so the test ended here\.$")
        self.assertIn("The owner decides", facts["State"])
        with self.assertRaisesRegex(ValueError, "The owner decides"):
            self.runs.start("final")
        self.assertEqual(self.done, ["PA-10", "PA-12", "PA-23", "all", "all"])

    def test_7_a_refusal_after_an_account_was_opened_that_should_not_be_open(self):
        real, first = steps.run_once, []

        def opens_too_much(parts):
            real(parts)
            if not first:
                first.append(1)
                with parts.database.change() as db:
                    db.execute("UPDATE applications SET stage = 'Open' WHERE client_id = 'FW3023'")
                parts.crm.change("FW3010", confirmed=True)
        with mock.patch.object(fixedparts.steps, "run_once", opens_too_much), refused(files.RECORD, when=lambda file: bool(first)):
            run, facts = self.start()
        self.assertEqual((self.done, run["ended"]), (self.once, True))
        [score] = [one for one in run["sets"] if one["set"] == testruns.F_APPLICATIONS]
        self.assertEqual((score["right"], score["of"], score["passed"], score["broken"][fixedparts.OPENED]), (0, 3, False, 1))
        self.assertEqual(facts["Rehearsal, not a score"], "Not passed")
        self.assertRegex(facts["Stops"], r"was already broken\. So it is a \"Fail\" and was not done again\.$")

    def test_8_another_error_in_the_place_of_a_refusal(self):
        with refused(files.RECORD, 0, when=lambda file: self.done[-1:] == ["all"] and a_save(file), error=OSError(28, "The disk is full")):
            run, facts = self.start()
        self.assertEqual((self.done, run["ended"], run["stops"], facts["Stops"]), (self.once, True, [], "The run did not stop."))
        [score] = [one for one in run["sets"] if one["set"] == testruns.F_APPLICATIONS]
        self.assertEqual((score["of"], score["passed"]), (3, False))
        self.assertLess(score["right"], 3)

    def test_9_the_program_is_ended_in_the_middle_of_a_reply(self):
        program = """import os, sys
from pathlib import Path
sys.path[:0] = sys.argv[1:3]
import test_stops
from app import fixedparts, sets
place = sets.replace(sets.FINAL, folder=Path(sys.argv[3]), registers=Path(sys.argv[3]) / "registers.xlsx")
for small in test_stops.small_numbers():
    small.start()
real = fixedparts.Copy.arrives
def arrives(copy, one):
    if one["no"] == "R04" and len(copy.clients) == 1:  # in the item of this reply
        os._exit(3)
    real(copy, one)
fixedparts.Copy.arrives = arrives
test_stops.the_runs(Path(sys.argv[4]), place).start("final")
"""
        ended = subprocess.run([sys.executable, "-W", "ignore", "-c", program, PROJECT, PROJECT / "code-tests", self.place.folder, self.runs.folder], capture_output=True, text=True)
        self.assertEqual(ended.returncode, 3, ended.stderr[-2000:])
        self.assertEqual((len(self.runs.final_run()["marks"]), self.runs.final_run()["ended"]), (3 + 3 + 1, False))
        self.assertEqual(len(list((self.runs.folder / "copies").iterdir())), 1)
        run, facts = self.start()
        self.assertEqual((self.done, run["ended"], self.passed(run)), (["R04", "checks"], True, [True] * 3))
        self.assertRegex(facts["Stops"], r"^The run stopped once\.\n.*, at reply R04: the program, or the laptop, stopped\. This item was done again once, from its start\.$")
        self.assertEqual(list((self.runs.folder / "copies").iterdir()), [])


class MoreAboutStops(Copies):
    def ends_in_the_middle(self, no, before_it_ends):
        """The program is ended, so nothing is cleaned up or saved after this moment."""
        real, clean_up, save = fixedparts.Copy.arrives, files.clean_up, self.runs._save

        class Ended(BaseException):
            pass

        def arrives(copy, one):
            if one["no"] == no and len(copy.clients) == 1:  # in the item of this reply
                before_it_ends(copy)
                self.runs._save = files.clean_up = lambda *_: None
                raise Ended
            real(copy, one)
        try:
            with mock.patch.object(fixedparts.Copy, "arrives", arrives), self.assertRaises(Ended):
                self.runs.start("final")
        finally:
            files.clean_up, self.runs._save, self.runs.running = clean_up, save, None

    def test_a_broken_line_before_the_program_was_ended_stays_fail(self):
        def closes_it(copy):
            with copy.parts.database.change() as db:
                db.execute("UPDATE applications SET stage = 'Closed'")
        self.ends_in_the_middle("R04", closes_it)
        before = list(self.done)
        run, facts = self.start()
        self.assertEqual(self.done, before + ["checks"])  # R04 is not done again
        [mark] = [one for one in run["marks"] if one["no"] == "R04"]
        self.assertEqual((set(mark["broken"]), testruns.is_right(mark), facts["Rehearsal, not a score"]), ({fixedparts.CLOSED, fixedparts.ALONE}, False, "Not passed"))
        self.assertEqual(list((self.runs.folder / "copies").iterdir()), [])

    def test_a_second_end_at_the_same_item_is_not_finished(self):
        for _ in range(2):
            self.ends_in_the_middle("R04", lambda copy: None)
        run, facts = self.start()
        self.assertEqual((self.done.count("R04"), run["not_finished"], run["ended"], len(run["stops"])), (2, True, False, 2))

    def test_a_model_that_stops_in_the_middle_is_a_stop_and_one_that_is_not_there_uses_no_try(self):
        reads, there = self.runs.ask, [True]

        def stops(messages, schema):
            if len(self.done) == 2 and self.done[1] == "PA-12":
                raise testruns.model.ModelStopped
            return reads(messages, schema)
        self.runs.ask, self.runs.is_there = stops, lambda: there[0]
        with mock.patch.object(testruns.model, "ask", stops):  # as if this were the real model
            run, _ = self.start()
            self.assertEqual((self.done, len(run["marks"]), len(run["stops"])), (["PA-10", "PA-12"], 1, 1))
            there[0] = False
            for _ in range(3):
                run, _ = self.start()
                self.assertEqual((len(self.done), len(run["stops"]), run.get("not_finished")), (2, 1, False))
                self.assertIn("Ollama does not answer", run["error"])
            there[0] = True
            run, facts = self.start()
        self.assertEqual((self.done, run["ended"]), (self.with_again("PA-12"), True))
        self.assertRegex(facts["Stops"], r"at form PA-12: the AI model stopped\. This item was done again once, from its start\.$")

    def test_the_time_of_the_stopped_try_is_not_counted(self):
        with refused(files.PAPER, when=lambda file: "PA-12" in str(file)):
            run, _ = self.start()
        self.assertEqual([one["no"] for one in run["marks"] if one["set"] == testruns.F_FORMS], ["PA-10", "PA-12", "PA-23"])

    def test_a_refusal_that_another_part_catches_counts_too(self):
        """A round goes on with the other clients. The note stays."""
        with refused(files.RECORD, when=lambda file: self.done[-1:] == ["R02"] and a_save(file)):
            run, _ = self.start()
        self.assertEqual((self.done, [one["no"] for one in run["stops"]]), (self.with_again("R02"), ["R02"]))

    def test_a_refused_file_outside_the_folder_of_this_run_is_no_stop(self):
        with tempfile.TemporaryDirectory() as other:
            self.runs.run_checks = lambda: files.read(Path(other), files.REGISTER)
            with refused(files.REGISTER), self.assertLogs(level="ERROR"):
                run, facts = self.start()
        self.assertEqual((run["ended"], run["stops"], [one["passed"] for one in run["sets"]][-1]), (True, [], False))

    def test_other_code_does_not_go_on(self):
        self.ends_in_the_middle("R04", lambda copy: None)
        with mock.patch.object(testruns, "fingerprint", lambda: "other"), self.assertRaisesRegex(ValueError, "another version of the tool"):
            self.runs.start("final")

    def test_a_refused_file_in_the_code_tests(self):
        """The command names the files of tests in which Windows refused a file. A failed check about AML in another file stays "Fail"."""
        for failed, again in ([], True), (["G2"], True), (["G17"], False):
            with self.subTest(failed):
                self.done.clear()
                results = [ALL_RIGHT | {"checks": ALL_RIGHT["checks"] | {one: [1, 2] for one in failed}, "refused": 1, "failed_for_another_reason": failed}, ALL_RIGHT]
                with tempfile.TemporaryDirectory() as folder:
                    runs = the_runs(Path(folder), self.place)
                    given = iter(results)
                    runs.run_checks = lambda: fixedchecks.looked_at(next(given))
                    with mock.patch.object(testruns.TestRuns, "_items", lambda *_, real=testruns.TestRuns._items: [one for one in real(*_) if one.set == testruns.CHECKS]):
                        runs.start("final")
                    run = runs.final_run()
                self.assertEqual(([one["again"] for one in run["stops"]], run["sets"][-1]["passed"]), ([again], again))


class AHeldPaper(Papers):
    """G81: another program holds the form of one client and the trust deed of another for a minute."""
    with_messages = with_aml_team = with_replies = True

    def test_it_waits_and_is_never_called_unreadable(self):
        form, trust = PretendModel(RIGHT["PA-01"]), PretendModel(RIGHT["PA-06"])
        for number in 1, 6:
            self.add_practice_client(number, confirmed=True)
        self.change_paper(6, 2, pdf("Trust deed", "The trustees hold the fund for all my grandchildren."))
        deed, own_form = self.parts.crm.file_of("FW3006", self.client(6)["papers"][1]["paper_id"]), self.parts.crm.file_of("FW3001", self.client(1)["papers"][0]["paper_id"])
        self.parts.ask = lambda words, schema: (form if "Orchardleigh" in str(words) else trust)(words, schema)

        def ours(part):
            number = {row["application_id"]: row["client_id"] for row in self.rows("applications")}
            return sorted(number[row["application_id"]] for row in self.rows(part) if number.get(row["application_id"]) in ("FW3001", "FW3006"))
        with refused(files.PAPER, 60, when=lambda file: file in (deed, own_form), times=1) as played:
            for _ in range(2):
                with self.assertRaises(ExceptionGroup) as problem:
                    steps.run_once(self.parts)
                self.assertEqual({type(one) for one in problem.exception.exceptions}, {files.Held})
                self.assertEqual((ours("findings"), ours("messages")), ([], []))
                self.assertLessEqual({row["stage"] for row in self.rows("applications") if row["client_id"] in ("FW3001", "FW3006")}, {"New"})
            played.now += 60
            steps.run_once(self.parts)
        [question] = [row for row in self.rows("findings")]
        self.assertEqual(question["what"], "The trust deed names a group of people, and not each person.")
        self.assertEqual(ours("findings"), ["FW3006"])
        self.assertIn("FW3001", ours("form_details"))
        self.assertNotIn(messages.SENT, {row["message_state"] for row in self.rows("messages") if row["application_id"] == question["application_id"]})

    def test_the_page_of_a_held_paper_says_that_it_is_held(self):
        self.take(1)
        browser, address = self.sign_in("newbusiness"), "/applications/AP-0002/form"
        self.assertEqual(browser.get(address).content[:5], b"%PDF-")
        with refused(files.PAPER):
            answer = browser.get(address)
        self.assertEqual(answer.status_code, 503)
        self.assertIn("Another program has this file open at the moment", answer.text)


if __name__ == "__main__":
    unittest.main()
