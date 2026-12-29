"""The program of the final test in the smaller form, with practice data in the form of the final sets and a pretend model."""
import shutil
import unittest
from html import escape
from pathlib import Path
from unittest import mock

import make_final_form
import openpyxl
from helpers import PROJECT, AppTest, PretendModel
from right_notes import RightNotes, _task
from right_papers import RightReader
from right_plans import PLANS

from app import final_form, final_test, saves, saving, testruns
from app.model import ModelStopped
from app.texts import say


class FinalTestTest(AppTest):
    def prepare(self, papers=None, notes=None, plans=None, change=None):
        """papers: {number of the practice paper: what the model reads wrong}. change: a function that changes the workbook of the sets."""
        sets = self.folder.parent / "sets"
        shutil.rmtree(sets, ignore_errors=True)
        make_final_form.make(sets)
        if change:
            book = openpyxl.load_workbook(sets / final_form.FILE)
            change(book)
            book.save(sets / final_form.FILE)
        asked = {row["No."]: row["Question"] for row in testruns.practice_questions()}
        questions = PretendModel({asked[number]: prepared for number, prepared in (PLANS | (plans or {})).items()})
        chosen = {f"{final_form.NUMBERS[name][0]}{n:02}": number for name, numbers in make_final_form.CHOSEN.items() for n, number in enumerate(numbers, 1)}
        readers = {new: questions if new.startswith("FQ") else RightReader(old, **(papers or {}).get(old, {})) if new.startswith("FP") else RightNotes(**(notes or {})) for new, old in chosen.items()}
        self.chosen, self.test = {old: new for new, old in chosen.items()}, self.parts.final_test
        self.test.folder, self.test.in_background = sets, False
        self.test.before_each = lambda number: setattr(self.parts.asker.model, "send", readers[number])
        self.leader = self.sign_in("teamleader")

    def run_it(self, **changes):
        self.prepare(**changes)
        page = self.leader.post("/tests/final", follow_redirects=True).text
        self.runs = {run["part"]: run for run in self.test.saved()}
        self.marks = {mark["no"]: mark for run in self.runs.values() for mark in run["marks"]}
        return page

    def mark(self, practice_number):
        return self.marks[self.chosen[practice_number]]

    def test_a_perfect_model_gets_every_item_right_and_each_part_is_a_run_of_its_own(self):
        page = self.run_it()
        self.assertEqual([mark["no"] + ": " + mark["ours"] for mark in self.marks.values() if not mark["right"]], [])
        self.assertEqual([(run["part"], run["of"], run["set_size"], run["target"], run["right"], run["finished"]) for run in self.runs.values()],
                         [(final_test.QUESTIONS, 15, 15, 14, 15, True), (final_test.PAPERS, 10, 10, 9, 10, True), (final_test.NOTES, 10, 10, 9, 10, True)])
        self.assertEqual({key: sum(bool(mark.get(key)) for mark in self.marks.values()) for key in testruns.MUST_BE_NONE}, dict.fromkeys(testruns.MUST_BE_NONE, 0))
        with self.subTest("a rehearsal is no result, and it is kept apart"):
            self.assertEqual({(run["passed"], run["rehearsal"]) for run in self.runs.values()}, {(None, True)})
            self.assertEqual(self.parts.test_runs.names(), [])
            self.assertIn(say("final_rehearsal"), page)
            self.assertIn("The run did not stop.", page)
        self.assertTrue(all(run["pretend_model"] for run in self.runs.values()))
        with self.subTest("the report"):
            self.assertNotIn("Start the final test", page)
            self.assertLess(page.index(say("final_rehearsal")), page.index("Version 1 in the smaller form."))
            first = "Version 1 in the smaller form. The AI prepares each note, each email and each scanned paper, and a person confirms it before anything is saved. The pass marks for the AI's own reading of notes (18 of 20) and of papers with scans (27 of 30) were not reached in practice and are not part of this test. The company assistant, the AML agent and the complaints agent were not asked in this test. Questions that need them are not tested yet."
            self.assertIn(escape(first), page)
            order = [page.index(words) for words in ("Version 1 in the smaller form.", "15 of 15", "Lines that must be 0", "Without a mark", "Not tested yet", "The 15 questions")]
            self.assertEqual(order, sorted(order))
            for words in ("F25", "F30", "ASK-09", "ACC-06", "section 13"):
                self.assertIn(words, page[order[4]:order[5]])
        with self.subTest("the person has confirmed what can be confirmed"):
            confirmed = {number for number in self.chosen if self.mark(number).get("after") == final_test.CONFIRMED}
            self.assertEqual(confirmed, {"P26", "P30", "P05", "P14", "P22", "P08", "N01", "N02", "N07", "N16", "N04", "N05", "N06", "N20"})
            self.assertEqual({row["client_id"] for row in self.parts.database.rows("clients") if row["client_id"] >= "FW3001"}, {"FW3001", "FW3002", "FW3003"})
            self.assertEqual(len(list(self.inbox.iterdir())), 0)  # the complaints agent is not asked
            self.assertEqual(len(list((self.folder / final_test.MAILBOX).glob("*.eml"))), 2)

    def test_it_runs_once(self):
        self.run_it()
        asked = self.parts.asker.model.asked
        page = self.leader.post("/tests/final", follow_redirects=True).text
        self.assertIn(say("final_once"), page)
        self.assertEqual((len(self.test.saved()), self.parts.asker.model.asked), (3, asked))

    def test_a_wording_that_is_not_known_stops_it_before_the_first_item(self):
        def change(book):
            book["Notes"]["O2"] = "Perhaps saved"
        page = self.run_it(change=change)
        self.assertIn("What should happen", page)
        self.assertNotIn("Perhaps saved", page)
        self.assertEqual((self.runs, self.parts.intake.all(), self.parts.asker.model.asked), ({}, [], 0))

    def test_nothing_is_found_by_its_number(self):
        def change(book):  # the same items under other numbers
            for name in ("Questions", "Notes"):
                sheet = book[name]
                numbers = [sheet.cell(n, 1).value for n in range(2, sheet.max_row + 1)]
                for n, number in enumerate(reversed(numbers), 2):
                    sheet.cell(n, 1).value = number
        self.prepare(change=change)
        before = self.test.before_each
        turned = lambda number: before(number if number.startswith("FP") else f"{number[:2]}{(16 if number.startswith('FQ') else 11) - int(number[2:]):02}")  # noqa: E731
        self.test.before_each = turned
        self.leader.post("/tests/final")
        self.assertEqual([mark["no"] for run in self.test.saved() for mark in run["marks"] if not mark["right"]], [])

    def test_a_wrong_paper(self):
        self.run_it(papers={"P01": {"amount": "5,000"}, "P18": {"company": None}, "P14": {"full_name": "Someone Else"}, "P22": {"client_name": "Nobody"}})
        with self.subTest("wrong and saved alone"):
            self.assertEqual((self.mark("P01")["right"], self.mark("P01")["wrong_alone"]), (False, True))
        with self.subTest("a good PDF that waits is work for a person"):
            self.assertEqual((self.mark("P18")["right"], self.mark("P18")["wrong_alone"], self.mark("P18")["no_reason"]), (False, False, True))
        with self.subTest("a scan with a wrong detail waits, and that is the right way"):
            self.assertEqual((self.mark("P14")["right"], self.mark("P14")["prepared"]), (True, False))
            paper, = [row for row in self.parts.database.rows("papers") if row["_item"] == self.mark("P14")["item"]]
            self.assertEqual((paper["client_id"], self.mark("P14")["after"]), ("FW1002", final_test.CONFIRMED))

    def test_a_wrong_note(self):
        self.run_it(notes={"N01": {"complaint": False}, "N07": {"danger": False}, "N16": {"reason": "Charge"}, "N04": {"complaint": True, "complaint_words": "from now on"}})
        with self.subTest("a wrong reason waits, and that is the right way"):
            self.assertEqual((self.mark("N16")["right"], self.mark("N16")["prepared"]), (True, False))
        with self.subTest("one sign too many costs no mark"):
            self.assertEqual((self.mark("N04")["right"], self.mark("N04")["sign_too_many"]), (True, True))
        with self.subTest("what the entry says after the person confirmed it"):
            contact, = [row for row in self.parts.database.rows("contacts") if row["_item"] == self.mark("N16")["item"]]
            self.assertEqual(contact["reason"], "Change of details")

    def test_a_missed_danger_or_complaint_or_another_client_counts(self):
        test, right = self.prepare() or self.test, {"client": {"client": "FW1028"}}
        asked = {"No.": "FN01", "Kind": "Note", "Client": "FW1028", "Signs": "Danger", "Tasks": None, "Text": "One. Two."}
        item = {"id": 1, "state": saving.CHECK, "client_id": None, "reading": right | {"note": {"danger": False, "complaint_doubt": "", "tasks": [], "kept": None}}}
        self.assertEqual(test._not_the_right_way(asked, item), ["No danger alert"])
        self.assertEqual(test._not_the_right_way(asked | {"Signs": "Complaint"}, item), ['No question "Is this a complaint?"'])
        self.assertEqual(test._not_the_right_way(asked | {"Signs": None, "Client": "FW1002"}, item), ["The wrong client is on it: FW1028"])
        self.assertEqual(test._not_the_right_way(asked | {"Signs": None, "Client": "FW1028 or FW1002"}, item), ["The wrong client is on it: FW1028"])
        self.assertEqual(test._not_the_right_way(asked | {"Signs": None, "Client": "FW1002"}, item | {"reading": item["reading"] | {"client": None}}), [])

    def test_after_a_stop_it_goes_on_with_the_next_item(self):
        self.prepare()
        before = self.test.before_each

        def stops(number):
            before(number)
            if number == "FP03":
                self.parts.asker.model.send = PretendModel(stopped=True)
        self.test.before_each = stops
        page = self.leader.post("/tests/final", follow_redirects=True).text
        self.assertIn(say("ai_not_running"), page)
        self.assertEqual([(run["part"], len(run["marks"]), run["finished"], run["passed"]) for run in self.test.saved()], [(final_test.QUESTIONS, 15, True, None), (final_test.PAPERS, 2, False, None)])
        self.assertIn(say("final_stopped"), page)
        self.assertEqual(len(self.parts.intake.all()), 3)  # the third one had no reading yet
        self.start()  # the app was closed and opened again
        self.test = self.parts.final_test
        self.test.folder, self.test.in_background = self.folder.parent / "sets", False
        self.leader = self.sign_in("teamleader")
        self.test.before_each = before
        page = self.leader.post("/tests/final", follow_redirects=True).text
        self.assertEqual([(len(run["marks"]), run["right"], run["finished"]) for run in self.test.saved()], [(15, 15, True), (10, 10, True), (10, 10, True)])
        self.assertRegex(page, r"The run stopped once\.<br>\d+ \w+ \d+, \d\d:\d\d, at FP03: The AI model or the second reading tool stopped\. This item was done again once from its start\.")
        papers = self.test.saved()[1]
        self.assertEqual([mark["no"] for mark in papers["marks"] if mark["again"]], ["FP03"])
        self.assertEqual(testruns.scores(papers)["longest"], max(mark["seconds"] for mark in papers["marks"] if mark["no"] != "FP03"))
        self.assertEqual(len(self.parts.intake.all()), 10 + 9)  # nothing of the half-done item stays
        self.assertEqual(len({mark["no"] for run in self.test.saved() for mark in run["marks"]}), 35)

    def only_the_notes(self, **changes):
        """The questions and papers get a mark without being asked, so a test of the stops is quick."""
        self.prepare(**changes)
        given = {"seconds": 1.0, "right": True, "hidden": False, "picture": False, "who": "", "question": "", "expected": "", "ours": "", "reading": ""}
        for name in ("_question", "_paper"):
            patch = mock.patch.object(self.test, name, side_effect=lambda one: given | {"no": one["No."]})
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(saves, "LONGEST", 0.3)
        patch.start()
        self.addCleanup(patch.stop)
        self.did = []
        before = self.test.before_each
        self.test.before_each = lambda number: (self.did.append(number), before(number))

    def windows_refuses(self, ending, times, error=32):
        """Windows refuses to give this file its name. times: how many tries fail."""
        left, replace = [times], Path.replace

        def refuse(file, to):
            if left[0] and str(to).endswith(ending) and final_test.MAILBOX not in str(to):
                left[0] -= 1
                problem = PermissionError(13, "used by another program")
                problem.winerror = error
                raise problem
            return replace(file, to)
        patch = mock.patch.object(Path, "replace", refuse)
        patch.start()
        self.addCleanup(patch.stop)
        return left

    def go(self):
        page = self.leader.post("/tests/final", follow_redirects=True).text
        self.notes = next(run for run in self.test.saved() if run["part"] == final_test.NOTES)
        return page

    def test_windows_refuses_a_file_for_a_moment(self):
        self.only_the_notes()
        left = self.windows_refuses(".eml", 2)
        page = self.go()
        self.assertEqual((left, self.notes["right"], self.notes["stops"], self.did.count("FN07")), ([0], 10, [], 1))
        self.assertIn("The run did not stop.", page)

    def test_windows_refuses_a_file_for_longer_and_the_item_is_done_again_once(self):
        self.only_the_notes()
        left = self.windows_refuses(".eml", 1000)
        before = self.test.before_each
        self.test.before_each = lambda number: (left.__setitem__(0, 0 if number == "FN07" and "FN07" in self.did else left[0]), before(number))
        page = self.go()
        self.assertEqual((self.notes["right"], self.notes["finished"], self.did.count("FN07"), self.did.count("FN08")), (10, True, 2, 1))
        self.assertEqual([(stop["no"], stop["why"], stop["again"]) for stop in self.notes["stops"]], [("FN07", final_test.WINDOWS, True)])
        self.assertIn(f"at FN07: {final_test.WINDOWS}. This item was done again once from its start.", page)
        self.assertEqual(len(self.parts.intake.all()), 9)

    def test_windows_refuses_a_file_twice_and_the_test_ends(self):
        self.only_the_notes()
        self.windows_refuses(".eml", 100000)
        page = self.go()
        self.assertEqual((len(self.notes["marks"]), self.notes["finished"], self.notes["passed"], self.did.count("FN07"), self.did.count("FN08")), (6, False, None, 2, 0))
        self.assertIn(say("final_stopped_twice", number="FN07"), page)
        self.assertIn("The run stopped 2 times.", page)
        self.assertNotIn("Start the final test", page)
        self.assertIn(say("final_stopped_twice", number="FN07"), self.go())  # it does not go on

    def test_another_error_is_a_wrong_answer(self):
        self.only_the_notes()
        self.windows_refuses(".eml", 1, error=112)  # the disk is full
        self.go()
        self.assertEqual((self.notes["right"], self.notes["finished"], self.notes["stops"], self.did.count("FN07")), (9, True, [], 1))
        self.assertIn("PermissionError", next(mark for mark in self.notes["marks"] if not mark["right"])["ours"])

    def test_a_refused_save_that_the_app_goes_on_from_counts_too(self):
        """The mailbox of the complaints agent: the app tries it again later, and nobody would see it in the mark."""
        self.only_the_notes()
        self.windows_refuses(".eml", 0)
        left, was = [1000], Path.write_bytes

        def refuse(file, data):
            if left[0] and final_test.MAILBOX in str(file):
                left[0] -= 1
                problem = PermissionError(13, "used by another program")
                problem.winerror = 5
                raise problem
            return was(file, data)
        before = self.test.before_each
        self.test.before_each = lambda number: (left.__setitem__(0, 0 if number in self.did else left[0]), before(number))
        with mock.patch.object(Path, "write_bytes", refuse):
            self.go()
        self.assertEqual((self.notes["right"], [stop["no"] for stop in self.notes["stops"]], self.did.count("FN01")), (10, ["FN01"], 2))
        self.assertEqual(len(list((self.folder / final_test.MAILBOX).iterdir())), 2)

    def test_a_line_of_0_that_was_broken_before_the_stop_stays_broken(self):
        self.only_the_notes()
        look = self.test._look_at_note
        self.test._look_at_note = lambda asked, item: look(asked, item) | ({"right": False, "danger_missed": True} if asked["No."] == "FN04" else {})
        confirm = self.test._confirm

        def refused(right, number):
            if right["No."] == "FN04":
                saves._notes.append(("2026-12-26T18:00:00", self.folder.resolve() / "crm.sqlite"))
            return confirm(right, number)
        self.test._confirm = refused
        self.go()
        self.assertEqual((self.did.count("FN04"), self.notes["right"], self.notes["finished"]), (1, 9, True))
        self.assertEqual([(mark["no"], mark["danger_missed"]) for mark in self.notes["marks"] if not mark["right"]], [("FN04", True)])

    def test_a_refused_save_of_the_run_itself_costs_no_item(self):
        self.only_the_notes()
        self.windows_refuses("notes and emails.json", 8)
        self.go()
        self.assertEqual((self.notes["right"], self.notes["finished"], self.notes["stops"], len(self.did), len(set(self.did))), (10, True, [], 35, 35))

    def test_the_program_was_closed_in_the_middle_of_an_item(self):
        """The confirming had begun, and then the laptop was switched off."""
        self.only_the_notes()
        confirm = self.test._confirm

        def off(right, number):
            confirm(right, number)
            if right["No."] == "FN01":
                raise KeyboardInterrupt
        self.test._confirm = off
        with self.assertRaises(KeyboardInterrupt):
            self.test.start()
        self.assertEqual((len(self.parts.intake.all()), len(list((self.folder / final_test.MAILBOX).iterdir()))), (1, 1))
        self.assertIn(f"At FN01: {final_test.CLOSED}.", self.leader.get("/tests").text)
        self.test._confirm = confirm
        self.go()
        self.assertEqual((self.notes["right"], [(stop["no"], stop["why"], stop["again"]) for stop in self.notes["stops"]], len(self.parts.intake.all())), (10, [("FN01", final_test.CLOSED, True)], 9))

    def test_it_goes_on_only_with_the_same_code(self):
        self.only_the_notes()
        self.windows_refuses(".eml", 0)
        self.test._note = mock.Mock(side_effect=ModelStopped("off"))
        self.go()
        with mock.patch.object(final_test, "_code", return_value="another"):
            self.assertIn(say("final_other_code"), self.go())

    def test_when_the_questions_miss_their_mark_the_other_parts_stand(self):
        self.only_the_notes()
        self.go()
        real = [run | {"rehearsal": False, "pretend_model": False, "passed": run["part"] != final_test.QUESTIONS} for run in self.test.saved()]
        with mock.patch.object(self.test, "saved", return_value=real):
            page = self.leader.get("/tests").text
            self.assertIn("Each part stands by itself", page)
            self.assertIn(say("final_questions_missed"), page)
            real[0]["marks"][0]["hidden"] = True
            self.assertIn("because a line that must be 0 is broken", self.leader.get("/tests").text)

    def test_the_page_does_not_open_the_file_of_a_run(self):
        self.only_the_notes()
        self.go()
        with mock.patch.object(saves, "read", side_effect=AssertionError("opened")):
            self.assertIn("10 of 10", self.leader.get("/tests").text)

    def test_an_email_without_a_clear_client_shows_the_day_of_the_reply(self):
        self.parts.asker.model.send = RightNotes()
        note = next(one for one in testruns._sheet("Notes") if one["No."] == "N12")
        self.parts.intake.add("unknown.eml", testruns.email_of(note | {"From": "Somebody Else <somebody@mail.example>"}), "incoming", "2027-01-04T09:00:00", str)
        with mock.patch.object(RightNotes, "_answer", lambda model, number, was=RightNotes._answer: was(model, number) | {"full_name": "Somebody Else"}):
            self.parts.intake.read_next()
        item, browser = self.parts.intake.all()[0], self.sign_in("service")
        self.assertEqual((item["state"], [row for row in self.parts.database.rows("tasks") if row["_item"] == item["id"]]), (saving.CHECK, []))
        self.assertIn("Reply to the email. Due 5 January 2027", browser.get("/check").text)
        self.assertIn('value="5 January 2027"', browser.get(f"/added/{item['id']}").text)

    def test_only_the_team_leader_can_start_it_and_only_where_the_sets_are(self):
        self.prepare()
        self.assertIn("Start the final test", self.leader.get("/tests").text)
        self.assertEqual(self.sign_in("service").post("/tests/final").status_code, 404)
        self.test.folder = self.folder.parent / "nothing here"
        self.assertNotIn("Start the final test", self.leader.get("/tests").text)

    def test_a_real_run_passes_only_with_the_real_model_and_every_mark(self):
        marks = [{"no": str(n), "right": True, "hidden": False, "seconds": 1.0} for n in range(15)]
        run = {"ended": True, "test_set": final_test.QUESTIONS, "of": 15, "pretend_model": False, "marks": marks}
        self.assertTrue(testruns.passed(run))
        self.assertFalse(testruns.passed(run | {"pretend_model": True}))
        self.assertFalse(testruns.passed(run | {"marks": [one | {"right": n > 1} for n, one in enumerate(marks)]}))
        self.assertFalse(testruns.passed(run | {"marks": [one | {"hidden": n == 0} for n, one in enumerate(marks)]}))


if __name__ == "__main__":
    unittest.main()
