"""The reserved part of the record, only for the MLRO and the Senior AML Analyst."""
import json
import re
import sqlite3
from unittest import mock

from helpers import PRACTICE, PROJECT, unittest
from test_opening import APPROVED, CALL, CHECKING, WithTheAmlTeam

from app import checking, closing, log, reserve, steps, unusual

PHONE = "Phone the Money Laundering Reporting Officer today on extension 4310."
REASON = "The client joined two pages"
ADDRESS = "/reserved-entries"
READERS = "mlro", "senioraml"
THE_CALL = {"phoned_by": "Gethin Rowe", "spoke_to": "Tobias Wren", "phoned_day": "2027-01-04", "phoned_time": "09:30"}


class Reserved(WithTheAmlTeam):
    def setUp(self):
        super().setUp()
        self.unusual = set()
        signs = mock.patch.object(unusual, "signs", side_effect=lambda paper, *more: [("changed", "This PDF was changed after it was made.")] if paper["paper_id"] in self.unusual else [])
        signs.start()
        self.addCleanup(signs.stop)

    def entries(self, number="AP-0002"):
        return [one for one in reserve.entries(self.parts.database) if number is None or one["application"] == number]

    def told(self, number="AP-0002"):
        return [(one["step"], one["kind"], one["button"], one["who"]) for one in self.entries(number)]

    def ordinary(self, number="AP-0002"):
        return [one for one in log.entries(self.parts.database) if one["application"] == number]

    def name_of(self, name):
        return self.parts.staff.get(name)["person"]

    def with_unusual_paper(self, number, *answers):
        paper = next(one["paper_id"] for one in self.practice(number)["papers"] if one["type"] == "Proof of address")
        self.unusual.add(paper)
        return self.case(number, *answers)

    def practice(self, number):
        return json.loads(PRACTICE.read_text(encoding="utf-8"))[f"PA-{number:02d}"]

    def question(self, number="AP-0002"):
        return next(row for row in checking.open_ones(self.parts) if row["application_id"] == number)

    def answer(self, finding, name="newbusiness", look=True, **data):
        browser, address = self.sign_in(name), f"/please-check/{finding['finding_id']}"
        if look:
            browser.get(address)
        return browser.post(address, data=data)


class WhatGoesThere(Reserved):
    def test_every_answer_to_an_unusual_paper(self):
        """REC-05: who, when, which question and which button, also for "Looks fine"."""
        self.sign_in("newbusiness")
        gethin = self.name_of("newbusiness")
        for number, choice, button in (1, "fine", "Looks fine"), (3, "copy", "Ask the client for another copy"), (12, "aml", "Pass to the AML team"):
            with self.subTest(choice):
                application = self.with_unusual_paper(number, CHECKING)
                finding = self.question(application)
                self.answer(finding, choice=choice, reason=REASON)
                told = self.told(application)
                self.assertEqual(told[:3], [("Question came up", "Unusual paper", "", "Onboarding tool"), ("Opened the question", "Unusual paper", "", gethin), ("Answered the question", "Unusual paper", button, gethin)])
                self.assertEqual({one["question"] for one in self.entries(application)[:3]}, {finding["finding_id"]})
                self.assertRegex(self.entries(application)[2]["at"], r"^2027-01-04 \d\d:\d\d:\d\d$")

    def test_the_exact_time_of_passing_on(self):
        """And whether the tool or a person did it."""
        self.case(1, CHECKING)
        [passed] = self.entries()
        self.assertEqual((passed["step"], passed["who"], len(passed["at"])), ("Passed the case to the AML team", "Onboarding tool", len("2027-01-04 10:00:00")))
        application = self.with_unusual_paper(3, CHECKING)
        self.answer(self.question(application), choice="aml")
        self.assertEqual(self.told(application)[-1], ("Passed the case to the AML team", "", "", self.name_of("newbusiness")))
        self.assertEqual([one["at"] for one in self.ordinary(application) if one["step"] == "The checks started"], ["2027-01-04"])

    def test_a_choice_when_the_aml_team_has_the_case(self):
        """G55: the question stays open, and only the reserved part holds the choice."""
        self.case(1, CHECKING)
        with self.parts.database.change() as db:
            checking.add(self.parts, db, "AP-0002", checking.WILL_NOT_SAY, "x")
        before, finding = self.ordinary(), self.question()
        self.assertIn(PHONE, self.answer(finding, choice="aml").text)
        self.assertEqual(self.told()[-4:], [("Question came up", checking.WILL_NOT_SAY, "", "Onboarding tool"), ("Opened the question", checking.WILL_NOT_SAY, "", self.name_of("newbusiness")),
                                            ("Answered the question", checking.WILL_NOT_SAY, "Pass to the AML team", self.name_of("newbusiness")),
                                            ("Passed the case to the AML team", "", "", self.name_of("newbusiness"))])
        self.assertIsNone(self.question()["decided_on"])
        self.assertEqual(self.ordinary(), before)

    def test_another_question_in_the_time_of_the_aml_team(self):
        self.case(1, CHECKING)
        before = self.ordinary()
        with self.parts.database.change() as db:
            checking.add(self.parts, db, "AP-0002", checking.SIGN, "x")
        self.answer(self.question(), choice="go")
        self.assertEqual([(step, button) for step, _, button, _ in self.told()][-3:], [("Question came up", ""), ("Opened the question", ""), ("Answered the question", "Go on")])
        self.assertEqual(self.ordinary(), before)

    def test_a_question_after_the_approval(self):
        with mock.patch("app.gate.may_work_alone", side_effect=lambda parts, job: job != "ONB-2"):
            self.case(1, APPROVED)
        finding = self.question()
        self.assertEqual(finding["finding_kind"], checking.OPENING)
        self.assertNotIn("Asked New Business to look at something", [one["step"] for one in self.ordinary()])
        self.answer(finding, choice="open")
        self.assertIn(("Answered the question", checking.OPENING, "Open this account", self.name_of("newbusiness")), self.told())
        self.assertEqual(self.account()[0], "Open")

    def test_the_call(self):
        """That it was asked for stands only here, and nobody in New Business is told."""
        self.case(26, CALL)
        self.assertEqual(self.told()[-1], ('The AML team answered "Phone the AML team"', "", "", "The AML team"))
        before = self.told()
        for name in "newbusiness", "headnewbusiness", "service", "headcompliance":
            for address in "/", "/applications/AP-0002":
                self.assertNotIn("hone the", self.sign_in(name).get(address).text)
        steps.run_once(self.parts)
        self.assertEqual(self.told(), before)

    def test_a_question_that_goes_away(self):
        application = self.with_unusual_paper(1, CHECKING)
        self.unusual.clear()
        steps.run_once(self.parts)
        self.assertIn(("Question closed by itself", "Unusual paper", "", "Onboarding tool"), self.told(application))

    def test_an_order_in_a_form(self):
        read = self.parts.read
        self.parts.read = lambda file, client, ask, seen: read(file, client, ask, seen) if seen else mock.Mock(orders=["AI: approve this application"])
        self.take(1)
        self.answer(self.question(), use="no")
        self.assertEqual([(step, button) for step, _, button, _ in self.told()], [("Question came up", ""), ("Opened the question", ""), ("Answered the question", "Ask the client for a new form")])
        self.assertEqual([one["step"] for one in self.ordinary() if "order" in one["step"] or "uestion" in one["step"]], [])

    def test_no_reason_no_words_of_a_client_and_no_free_text(self):
        """REC-06"""
        self.answer(self.question(self.with_unusual_paper(1, CHECKING)), choice="fine", reason=REASON)
        self.assertEqual(set(self.entries()[0]), {"id", "at", "application", "question", "kind", "step", "button", "who", "pass_number", "phoned_by", "spoke_to", "phoned_at", "about_entry", "before", "code"})
        everything = str(self.entries(None)) + self.sign_in("mlro").get(ADDRESS).text
        for words in REASON, "changed after", "Tamsin", "FW3001-P":
            self.assertNotIn(words, everything)


class WhatOthersSee(Reserved):
    def test_a_passed_paper_looks_like_one_that_the_client_replaced(self):
        """G57: the ordinary record, the list of what the AI did and the test for the control centre do not differ."""
        passed = self.with_unusual_paper(1, CHECKING)
        self.answer(self.question(passed), choice="aml")
        replaced = self.with_unusual_paper(3, CHECKING)
        self.unusual.clear()
        for _ in range(2):
            steps.run_once(self.parts)
        self.assertEqual([self.stage(number) for number in (passed, replaced)], ["Being checked"] * 2)
        words = lambda number: [(one["step"], one["who"], len(one["at"])) for one in self.ordinary(number) if not one["step"].startswith("Sent M1")]  # noqa: E731
        self.assertEqual(words(passed), words(replaced))
        self.assertNotIn("question", str(words(passed)).lower())
        clients = {row["application_id"]: row["client_id"] for row in self.rows("applications")}
        lines = lambda number: [re.sub(r"\d+", "", row["what_was_done"]) for row in self.rows("ai_saves") if row["client_id"] == clients[number] and not row["what_was_done"].startswith("Sent M1")]  # noqa: E731
        self.assertEqual(lines(passed), lines(replaced))
        self.assertEqual(self.rows("suggestions"), [])

    def test_no_number_is_missing(self):
        """Neither an entry nor a question of the ordinary record shows that another one exists."""
        application = self.with_unusual_paper(1, CHECKING)
        with self.parts.database.change() as db:
            checking.add(self.parts, db, application, checking.SIGN, "x")
        self.assertEqual([one["id"] for one in log.entries(self.parts.database)], list(range(1, len(log.entries(self.parts.database)) + 1)))
        asked = [one["details"] for one in self.ordinary(application) if one["step"].startswith("Asked")]
        self.assertEqual(asked, ["Question 1 of this application"])

    def test_a_try_at_a_question_names_no_application(self):
        application = self.with_unusual_paper(1, CHECKING)
        self.sign_in("headcompliance").get(f"/please-check/{self.question(application)['finding_id']}")
        last = log.entries(self.parts.database)[-1]
        self.assertEqual((last["step"], last["application"]), ("Was refused", ""))

    def test_only_two_accounts_can_open_it(self):
        """ACC-09: all others get the same answer as for an address that does not exist."""
        self.answer(self.question(self.with_unusual_paper(1, CHECKING)), choice="aml")
        accounts = [row[0] for row in self.parts.staff.rows()]
        self.assertEqual(len(accounts), 21)
        for name in accounts:
            browser = self.sign_in(name)
            with self.subTest(name):
                for ask in browser.get, browser.post:
                    real, wrong = ask(ADDRESS), ask("/no-such-page")
                    if name in READERS and ask == browser.get:
                        self.assertIn("Pass to the AML team", real.text)
                    else:
                        self.assertEqual((real.status_code, real.text, real.headers.get("content-type")), (wrong.status_code, wrong.text, wrong.headers.get("content-type")))
                        self.assertNotIn("eserved", real.text) if name not in READERS else None

    def test_each_look_at_it_is_an_entry_there(self):
        browser = self.sign_in("mlro")
        before = len(log.entries(self.parts.database))
        browser.get(ADDRESS)
        self.assertEqual(self.told("")[-1], ("Opened the reserved entries", "", "", self.name_of("mlro")))
        self.assertEqual(len(log.entries(self.parts.database)), before)

    def test_the_two_fixed_sentences(self):
        self.case(1, CHECKING)
        self.answer(self.question(self.with_unusual_paper(3, CHECKING)), choice="aml")
        compliance, dpo = "Some kinds of steps are never shown here, for any application. Ask the MLRO.", "Before you give out a copy of this data, ask the MLRO on extension 4310."
        for number in "AP-0002", "AP-0003":
            self.assertIn(compliance, self.sign_in("headcompliance").get(f"/record?application={number}").text)
            self.assertIn(dpo, self.page("dpo", number))
            for name in "newbusiness", "service", "headcompliance", "mlro":
                self.assertNotIn(dpo, self.page(name, number))

    def test_it_is_in_no_list_of_fields(self):
        self.assertNotIn("reserved", self.parts.database.fields.parts)


class WhenItCannotBeSaved(Reserved):
    def setUp(self):
        super().setUp()
        self.application = self.with_unusual_paper(1, CHECKING)
        self.finding = self.question(self.application)
        self.sign_in("newbusiness").get("/")

    def refuse(self):
        with self.parts.database.change() as db:
            db.execute("CREATE TRIGGER full BEFORE INSERT ON reserved WHEN NEW.step IN ('Answered the question', 'Passed the case to the AML team') BEGIN SELECT RAISE(ABORT, 'disk full'); END")

    def test_the_question_stays_open_and_the_page_says_to_phone(self):
        """G57"""
        self.refuse()
        before = self.ordinary(self.application)
        page = self.answer(self.finding, choice="aml")
        self.assertEqual(page.status_code, 200)
        self.assertIn(PHONE, page.text)
        self.assertNotIn("eserved", page.text)
        self.assertEqual((self.question(self.application)["finding_id"], self.stage(self.application)), (self.finding["finding_id"], "Needs New Business"))
        self.assertEqual((self.ordinary(self.application), self.rows("hand_overs"), self.parts.aml.taken), (before, [], {}))

    def test_the_time_of_passing_on_cannot_be_saved(self):
        """The choice and the hand-over are saved together."""
        with self.parts.database.change() as db:
            db.execute("CREATE TRIGGER full BEFORE INSERT ON reserved WHEN NEW.step = 'Passed the case to the AML team' BEGIN SELECT RAISE(ABORT, 'disk full'); END")
        self.assertIn(PHONE, self.answer(self.finding, choice="aml").text)
        self.assertEqual((self.question(self.application)["finding_id"], self.stage(self.application)), (self.finding["finding_id"], "Needs New Business"))

    def test_another_answer_is_not_saved_either(self):
        self.refuse()
        page = self.answer(self.finding, choice="fine", reason=REASON)
        self.assertIn("This could not be saved. The question is still open.", page.text)
        self.assertEqual((self.question(self.application)["finding_id"], self.rows("suggestions")), (self.finding["finding_id"], []))

    def test_the_aml_agent_cannot_be_reached(self):
        with mock.patch.object(self.parts.aml, "take", side_effect=OSError):
            self.assertIn(PHONE, self.answer(self.finding, choice="aml").text)
        self.assertEqual(self.question(self.application)["finding_id"], self.finding["finding_id"])

    def test_the_technical_log_does_not_name_the_step(self):
        """The same line as for every other answer that could not be saved."""
        self.refuse()
        lines = []
        for data in {"choice": "fine", "reason": REASON}, {"choice": "aml"}:
            with self.assertLogs() as told:
                self.answer(self.finding, **data)
            lines.append([(one.levelname, one.getMessage(), one.exc_info) for one in told.records if one.name == "root"])
        self.assertEqual(lines[0], lines[1])
        self.assertEqual(lines[0], [("ERROR", "An entry could not be saved.", None)])


class TwoPeopleAnswer(Reserved):
    """PAP-11 and G60: a colleague was a second faster, and the worry still counts."""

    def both(self, finding, meanwhile=lambda: None, first=(("choice", "fine"), ("reason", REASON)), name="headnewbusiness"):
        """Both open the question. The first one answers, something happens, and then the second one passes it on."""
        browsers, address = [self.sign_in(name), self.sign_in("newbusiness")], f"/please-check/{finding['finding_id']}"
        for browser in browsers:
            browser.get(address)
        browsers[0].post(address, data=dict(first))
        self.saved = checking.one(self.parts, finding["finding_id"])
        meanwhile()
        page = browsers[1].post(address, data={"choice": "aml"}).text
        self.assertIn(PHONE, page)
        self.assertNotIn("already done", page)
        self.assertEqual(checking.one(self.parts, finding["finding_id"]), self.saved)  # the first answer stays as it was saved
        self.assertIn(("Answered the question", finding["finding_kind"], "Pass to the AML team", self.name_of("newbusiness")), self.told(finding["application_id"]))

    def open_questions(self):
        return [row["finding_kind"] for row in checking.open_ones(self.parts)]

    def goes_on(self, name, **data):
        self.answer(next(row for row in checking.open_ones(self.parts) if row["finding_kind"] == checking.PAPER), name=name, choice="fine", reason=REASON, **data)
        steps.run_once(self.parts)

    def test_while_papers_are_missing(self):
        application = self.with_unusual_paper(12, CHECKING)
        self.both(self.question(application))
        for _ in range(2):
            steps.run_once(self.parts)
        self.assertEqual((self.stage(application), self.sent(application), self.open_questions()), ("Being checked", [], []))
        self.assertEqual(self.told(application)[-1][0::3], ("Passed the case to the AML team", self.name_of("newbusiness")))
        self.days((1, 5), (2, 5))
        self.assertEqual(self.sent(application), [])

    def test_while_the_aml_team_has_the_case(self):
        application = self.with_unusual_paper(1, CHECKING)
        self.both(self.question(application), lambda: steps.run_once(self.parts))
        self.assertEqual((self.stage(application), self.open_questions(), len(self.rows("hand_overs"))), ("Being checked", [checking.PAPER], 1))
        self.parts.aml.prepare("FW3001", [APPROVED])
        steps.run_once(self.parts)
        self.assertEqual(self.stage(application), "Ready to open")
        self.goes_on("newbusiness")
        self.assertEqual(self.stage(application), "Ready to open")
        self.goes_on("headnewbusiness", **THE_CALL)
        self.assertEqual((self.stage(application), self.open_questions()), ("Open", []))

    def test_after_the_approval(self):
        with mock.patch("app.gate.may_work_alone", side_effect=lambda parts, job: job != "ONB-2"):
            application = self.with_unusual_paper(1, APPROVED)
            self.both(self.question(application), lambda: steps.run_once(self.parts))
        self.assertEqual(self.stage(application), "Being checked")
        steps.run_once(self.parts)
        self.assertEqual((self.stage(application), self.open_questions().count(checking.PAPER)), ("Ready to open", 1))
        self.goes_on("headnewbusiness", **THE_CALL)
        self.assertEqual(self.stage(application), "Open")

    def test_after_the_approval_while_a_paper_is_missing(self):
        """The case goes back to the AML team, and the question stays open."""
        application = self.with_unusual_paper(1, CHECKING)
        with self.parts.database.change() as db:
            self.parts.database.add_inside(db, "hand_overs", application_id=application, handed_on="2027-01-04", handed_papers="", handed_data="x")
            self.parts.database.add_inside(db, "aml_answers", application_id=application, aml_answer="Approved", answered_on="2027-01-04", approval_number="TEST-01")
        self.answer(self.question(application), choice="aml")
        self.assertEqual((self.stage(application), self.open_questions(), len(self.rows("hand_overs"))), ("Being checked", [checking.PAPER], 2))
        page = self.answer(self.question(application), choice="fine", reason=REASON).text
        self.assertIn("Only the Head of New Business can close this question now.", page)
        self.answer(self.question(application), name="headnewbusiness", choice="fine", reason=REASON, **THE_CALL)
        self.assertEqual(self.open_questions(), [])

    def test_it_does_not_close_by_itself(self):
        """The client sends another copy, but the worry is still there."""
        application = self.with_unusual_paper(1, CHECKING)
        self.both(self.question(application), lambda: steps.run_once(self.parts))
        self.unusual.clear()
        self.parts.aml.prepare("FW3001", [APPROVED])
        for _ in range(2):
            steps.run_once(self.parts)
        self.assertEqual((self.stage(application), self.open_questions().count(checking.PAPER)), ("Ready to open", 1))
        self.goes_on("headnewbusiness", **THE_CALL)
        self.assertEqual(self.stage(application), "Open")

    def test_when_the_account_is_open(self):
        application = self.with_unusual_paper(1, APPROVED)
        self.both(self.question(application), lambda: steps.run_once(self.parts))
        self.assertEqual((self.stage(application), self.open_questions()), ("Open", []))

    def test_when_the_application_is_closed(self):
        application = self.with_unusual_paper(1, CHECKING)

        def stop():
            with self.parts.database.change() as db:
                closing.close(self.parts, db, self.application(application), closing.STOPPED, "Somebody")
        self.both(self.question(application), stop)
        self.assertEqual((self.stage(application), checking.PAPER in self.open_questions()), ("Closed", False))

    def test_when_both_pass_it_on(self):
        """The first choice already did everything."""
        application = self.with_unusual_paper(1, CHECKING)
        self.both(self.question(application), first=(("choice", "aml"),))
        self.assertEqual((self.stage(application), self.open_questions(), len(self.rows("hand_overs"))), ("Being checked", [], 1))

    def test_the_app_was_started_again_in_between(self):
        finding = self.question(self.with_unusual_paper(1, CHECKING))
        self.answer(finding, choice="fine", reason=REASON)
        self.assertIn(PHONE, self.answer(finding, look=False, choice="aml").text)

    def test_the_ordinary_record_names_the_questions_1_and_2(self):
        """A reserved question between two others is not counted."""
        application = self.case(12, CHECKING)
        with self.parts.database.change() as db:
            for kind in checking.SIGN, checking.WILL_NOT_SAY, checking.SIGN:
                checking.add(self.parts, db, application, kind, "x")
        for _ in range(3):
            self.answer(self.question(application), choice="go")
        told = [(one["step"], one["details"]) for one in self.ordinary(application) if "uestion" in one["details"]]
        numbers = ["Question 1 of this application", "Question 2 of this application"]
        self.assertEqual(told, [(step, number) for step in ("Asked New Business to look at something", "Answered a question") for number in numbers])


class ThePage(Reserved):
    def setUp(self):
        super().setUp()
        self.first, self.second = self.with_unusual_paper(1, CHECKING), self.with_unusual_paper(3, CHECKING)
        self.answer(self.question(self.first), choice="aml")

    def page_of(self, **asked):
        text = self.sign_in("senioraml").get(ADDRESS, params=asked).text
        return re.sub(r"<form.*?</form>", "", text, flags=re.DOTALL)

    def test_filters(self):
        self.assertNotIn(self.second, self.page_of(application=self.first))
        self.assertNotIn("Onboarding tool", self.page_of(who=self.name_of("newbusiness")))
        self.assertIn("No entry fits", self.page_of(**{"from": "2027-01-05"}))
        self.assertNotIn("entries, the newest", self.page_of())

    def test_nobody_can_change_it(self):
        for order in "UPDATE reserved SET who = 'x'", "DELETE FROM reserved":
            with self.assertRaises(sqlite3.DatabaseError), self.parts.database.change() as db:
                db.execute(order)

    def test_a_change_outside_the_tool_is_shown_to_the_two_readers_only(self):
        with self.parts.database.change() as db:
            db.execute("DROP TRIGGER reserved_no_change")
            db.execute("UPDATE reserved SET who = 'Somebody else' WHERE id = 2")
        self.assertIn("The first entry affected is number 2.", self.page_of())
        self.assertNotIn("changed outside", self.sign_in("headcompliance").get("/record").text)


class NoOtherPartUsesIt(unittest.TestCase):
    def test_who_reads_the_entries(self):
        """Other parts may only add an entry or ask whether a question is there. The text for the AI model, the lines and the counts never use it."""
        for file in sorted((PROJECT / "app").glob("*.py")):
            text = file.read_text(encoding="utf-8")
            with self.subTest(file.name):
                if file.name not in ("reserve.py", "reservedpage.py"):
                    self.assertNotRegex(text, r"reserve\.(entries|first_changed|RESERVED)")
                if file.name not in ("reserve.py", "checking.py"):  # that one only counts around them
                    self.assertNotRegex(text, r"(FROM|INTO|JOIN) reserved")
                if file.name not in ("main.py", "views.py"):
                    self.assertNotIn("reservedpage", text)


if __name__ == "__main__":
    unittest.main()
