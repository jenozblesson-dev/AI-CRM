""""Needs you", the sentence and the path of an application, and the work without the AI."""
import json
import re
from datetime import date
from html import escape
from unittest import mock

from helpers import PRACTICE, unittest
from test_opening import APPROVED, CALL, CHECKING, MORE, WithTheAmlTeam
from test_papers import sheet

from app import access, checking, gate, log, main, model, second_checks, status, steps, testruns

STOPPED = "The AI is not running. New forms, prepared answers and new details wait. Reminders, closing and opening go on, because they need no AI."
WAITING = "Waiting for Rowan Ackerley to send photo ID and 4 other things. The next reminder goes out on Monday 11 January."


class Pages(WithTheAmlTeam):
    def home(self, name="newbusiness"):
        """What waits for this person: the tasks in the CRM, and the first page of the section."""
        return self.tasks(name) + self.sign_in(name).get("/").text

    def listed(self, name="newbusiness"):
        """The numbers of the applications under "Needs you", from top to bottom."""
        return [one.application["application_id"] if one.application else None for one in status.needs_you(self.parts, access.of(self.parts.staff.get(name)))]


class NeedsYou(Pages):
    def test_the_26_applications_on_their_first_day(self):
        """PAG-01"""
        prepared = json.loads(PRACTICE.read_text(encoding="utf-8"))
        for row in sheet("Applications"):
            if row["No."] != "PA-02":  # it waits in the CRM until a person confirms the scan
                self.case(int(row["No."][3:]), *prepared[row["No."]]["aml_answers"])
        self.sign_in("newbusiness")
        clients = {row["application_id"]: row["client_id"] for row in self.rows("applications")}
        self.assertEqual([clients[number] for number in self.listed()], [f"FW30{number}" for number in range(16, 23)])
        self.assertEqual(self.listed("headnewbusiness")[:7], self.listed())
        self.assertEqual((len(self.tasks("newbusiness").splitlines()), "7 things need you" in self.home()), (7, True))

    def test_it_is_empty_on_the_first_day(self):
        """G2"""
        self.assertIn("Nothing needs you now.", self.home())
        steps.run_once(self.parts)
        self.assertIn("Nothing needs you now.", self.home())

    def test_the_order(self):
        """A late application, a question of the client, something to check, a failed opening check, 30 days without a step, a second check."""
        self.sign_in("newbusiness")
        self.on(4)
        self.case(1, CHECKING)       # AP-0002: complete today, so it is due on 11 January
        self.case(16)                # AP-0003: something to check
        self.case(26, CALL)          # AP-0004: being checked, and nobody here sees that a call is asked for
        self.assertEqual(self.listed(), ["AP-0003"])
        self.on(8)
        self.assertEqual(self.listed(), ["AP-0003"])
        self.on(11)
        self.assertEqual(self.listed(), ["AP-0002", "AP-0004", "AP-0003"])  # both are complete since 4 January
        self.assertIn("Due today", self.home())
        self.on(12)
        self.assertIn("Late since 11 January 2027", self.home())
        self.days((1, 13), (2, 5))
        self.assertEqual(self.listed()[:3], ["AP-0002", "AP-0004", "AP-0003"])

    def test_a_failed_opening_check(self):
        self.case(1, CHECKING)
        gate.use_switch(self.parts, gate.OPENING, "Off", "Sunita Perrow")
        self.parts.aml.prepare("FW3001", [APPROVED])
        steps.run_once(self.parts)
        self.assertIn("Automatic opening is off. Open this account with one click.", self.home())

    def test_a_second_check_is_only_for_the_head(self):
        self.case(1, APPROVED)
        self.assertTrue(second_checks.waiting(self.parts))
        self.sign_in("newbusiness")
        self.assertEqual(self.listed(), [])
        self.assertIn("second check", self.home("headnewbusiness"))

    def test_nobody_else_has_the_list(self):
        self.take(16)
        self.assertIn("in your tasks", self.home())
        for name in ("service", "mlro", "headcompliance"):
            self.assertNotRegex(self.home(name), "you, in your tasks|Nothing needs you", name)

    def test_one_line_for_each_application(self):
        self.take(1, first_amount=6000, option="Growth")
        self.assertEqual(len(checking.open_ones(self.parts)), 2)
        self.sign_in("newbusiness")
        self.assertEqual(self.listed(), ["AP-0002"])
        self.assertIn("and 1 more", self.home())


class TheSentence(Pages):
    def sentence(self, name="newbusiness", number="AP-0001"):
        self.sign_in(name)
        return status.sentence(self.parts, self.application(number), access.of(self.parts.staff.get(name)))

    def test_rowan_ackerley(self):
        """PAG-02"""
        steps.run_once(self.parts)
        self.assertEqual(self.sentence(), WAITING)
        page = self.page("newbusiness", "AP-0001")
        self.assertIn(WAITING, page)
        self.assertLess(page.index(WAITING), page.index("What we need"))

    def test_what_happens_next(self):
        for day, words in ((11, "The next reminder goes out on Monday 18 January."), (18, "Without an answer, the application closes on Wednesday 3 February.")):
            self.days((1, 4), (1, day))
            self.assertTrue(self.sentence().endswith(words), self.sentence())
        self.days((1, 19), (2, 3))
        self.assertEqual(self.sentence(), "Closed on 3 February 2027: No reply. When Rowan Ackerley writes to us by 3 February 2028, the Head of New Business can open it again.")

    def test_all_others_read_that_it_is_in_progress(self):
        """ACC-07"""
        steps.run_once(self.parts)
        for name in "service", "headcompliance":
            self.assertEqual(self.sentence(name), "The application of Rowan Ackerley is in progress. New Business can answer questions about it.")

    def test_every_stage(self):
        self.case(1, APPROVED)
        self.case(16)
        self.case(26, CALL)
        self.case(23, CHECKING)
        self.assertEqual(self.sentence(number="AP-0002"), "The account has been open since 4 January 2027. Nothing more is needed.")
        self.assertEqual(self.sentence(number="AP-0003"), "New Business looks at this first: product rule. Nothing goes out to Wystan Pellow until then.".replace("Wystan Pellow", self.name("AP-0003")))
        self.assertEqual(self.sentence("service", "AP-0003"), f"The application of {self.name('AP-0003')} is in progress. New Business can answer questions about it.")
        for number in "AP-0004", "AP-0005":  # a call is asked for in the first one
            self.assertEqual({self.sentence(name, number) for name in ("newbusiness", "headnewbusiness", "mlro")}, {"Being checked since 4 January 2027. We go on when the checks are done."})
            self.assertEqual({self.sentence(name, number) for name in ("service", "headcompliance")}, {f"The application of {self.name(number)} is in progress. New Business can answer questions about it."})

    def name(self, number):
        return self.parts.crm.client(self.application(number)["client_id"])["client"]["client_name"]

    def test_an_approved_account_that_cannot_open_looks_the_same_for_all_others(self):
        self.case(1, CHECKING)
        gate.use_switch(self.parts, gate.OPENING, "Off", "Sunita Perrow")
        self.parts.aml.prepare("FW3001", [APPROVED])
        steps.run_once(self.parts)
        self.assertEqual(self.sentence(number="AP-0002"), f"The checks of {self.name('AP-0002')} are done. Automatic opening is off. Open this account with one click.")
        self.assertEqual(self.sentence("service", "AP-0002"), f"The application of {self.name('AP-0002')} is in progress. New Business can answer questions about it.")

    def test_a_paper_for_the_aml_team(self):
        """G12"""
        self.case(25, MORE)
        self.assertIn("to send source of wealth evidence.", self.sentence(number="AP-0002"))
        self.assertNotIn("send", self.sentence("service", "AP-0002"))

    def test_the_path_marks_the_step_with_a_word(self):
        self.case(1, CHECKING)
        self.assertEqual([(step, mark) for step, mark in status.path(self.parts, self.application("AP-0002"))], [("Application", "Done"), ("Papers", "Done"), ("Checks", "Now"), ("Open", "Later")])
        self.assertEqual([mark for _, mark in status.path(self.parts, self.application("AP-0001"))], ["Done", "Now", "Later", "Later"])
        self.parts.aml.prepare("FW3001", [APPROVED])
        steps.run_once(self.parts)
        self.assertEqual([mark for _, mark in status.path(self.parts, self.application("AP-0002"))], ["Done"] * 4)
        self.assertIn('aria-current="step"', self.page("newbusiness", "AP-0001"))


class OnlyFixedSentences(Pages):
    def test_the_ai_model_is_never_asked_for_the_sentence(self):
        """PAG-03: with all 26 applications, their forms read without a mistake, and each page opened."""
        testruns.add_all(self.parts.crm, self.parts.aml)
        self.parts.read, self.parts.ask = testruns.read_right, mock.Mock(side_effect=AssertionError)
        with mock.patch.object(main.model, "is_there", return_value=True):
            main.one_round(self.parts)
        browser, applications = self.sign_in("newbusiness"), self.rows("applications")
        self.assertEqual(len(applications), 26)  # FW1016 and all but the scan
        for one in applications:
            page = browser.get(f"/applications/{one['application_id']}").text
            self.assertIn(f'<p class="why">{escape(status.sentence(self.parts, one, access.JOBS["New Business adviser"]))}</p>', page)
        self.parts.ask.assert_not_called()


class WithoutTheAi(Pages):
    def stop(self):
        def stopped(*_):
            raise model.ModelStopped("off")
        self.parts.ask = stopped

    def test_reminders_go_on_and_a_new_form_waits(self):
        """PAG-04 and G26"""
        steps.run_once(self.parts)
        self.add_practice_client(1)
        self.stop()
        with self.assertLogs(level="WARNING"):
            self.days((1, 5), (1, 11))
        self.assertEqual(self.sent("AP-0001"), [("M1", "2027-01-04"), ("M3", "2027-01-11")])
        self.assertEqual((self.rows("form_details"), self.stage()), ([], "New"))
        self.assertIn(STOPPED, self.home())
        self.assertNotIn(STOPPED, self.home("service"))

    def waiting_form(self, number=1):
        self.model = self.parts.ask = None
        self.add_practice_client(number, confirmed=True)
        self.stop()
        with self.assertLogs(level="WARNING"):
            steps.run_once(self.parts)
        return self.sign_in("newbusiness")

    def by_hand(self, **changes):
        return {"first_kind": "Single payment", "first_amount": "5,000", "option": "Balanced", "letters_to": "My home address", "ni_number": "QQ 12 34 01 A", "tax_year": "2026 to 2027",
                "old_enough": "Yes", "lives_in_uk": "Yes", "within_limit": "Yes", "signed_by": "FW3001-1", "signed_on": "2027-01-02"} | changes

    ADDRESS = "/applications/AP-0002/form-by-hand"

    def test_new_business_fills_in_a_form_by_hand(self):
        browser = self.waiting_form()
        self.assertIn("form-by-hand", self.home())
        self.assertIn("Address for letters", browser.get(self.ADDRESS).text)
        browser.post(self.ADDRESS, data=self.by_hand())
        [details] = self.rows("form_details")
        self.assertEqual((details["first_amount"], details["signed_by"], details["signed_on"], details["ni_number"], details["no_ni_number"]), (5000, "Tamsin Orchardleigh", "2027-01-02", "QQ 12 34 01 A", "No"))
        entry = next(one for one in log.entries(self.parts.database) if one["step"] == "Filled in the application form by hand")
        self.assertEqual((entry["who"], entry["application"]), ("Gethin Rowe", "AP-0002"))
        self.assertEqual([row["what_was_done"] for row in self.rows("ai_saves") if row["client_id"] == "FW3001"], [])
        steps.run_once(self.parts)
        self.assertEqual(self.stage(), "Being checked")

    def test_what_makes_no_sense_is_not_saved(self):
        browser = self.waiting_form()
        for wrong in ({"first_amount": "a lot"}, {"ni_number": "12 34"}, {"signed_on": "soon"}, {"first_kind": "Gold"}):
            with self.subTest(wrong):
                page = browser.post(self.ADDRESS, data=self.by_hand(**wrong)).text
                self.assertIn("does not look like", page)
                self.assertIn("My home address", page)
        self.assertEqual(self.rows("form_details"), [])

    def test_an_empty_part_is_asked_for(self):
        browser = self.waiting_form()
        browser.post(self.ADDRESS, data=self.by_hand(option="", signed_by="", signed_on=""))
        steps.run_once(self.parts)
        self.assertEqual({row["type"] for row in self.rows("needed_papers") if row["application_id"] == "AP-0002" and row["state"] == "Needed"}, {"Investment option", "Signature"})

    def test_the_first_one_counts(self):
        """RUN-02: another person, or the AI, was faster."""
        first, second = self.waiting_form(), self.sign_in("headnewbusiness")
        first.post(self.ADDRESS, data=self.by_hand())
        self.assertIn("This was already done.", second.post(self.ADDRESS, data=self.by_hand(first_amount="9,000")).text)
        self.assertEqual(self.details()["first_amount"], 5000)

    def test_only_new_business(self):
        self.waiting_form()
        for name in ("service", "mlro", "headcompliance", "dpo"):
            self.assertEqual(self.sign_in(name).get(self.ADDRESS).status_code, 404, name)


class IsTheAiThere(unittest.TestCase):
    def test_no_model_is_loaded_to_find_out(self):
        for listed, there in ([{"name": "gemma4:e4b"}], True), ([{"name": "another:1b"}], False), (None, False):
            with self.subTest(listed), mock.patch.object(model.urllib.request, "build_opener") as opener:
                if listed is None:
                    opener.return_value.open.side_effect = OSError
                opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps({"models": listed}).encode()
                self.assertEqual(model.is_there(), there)
                self.assertTrue(opener.return_value.open.call_args.args[0].endswith("/api/tags"))


class PastTheLastBankHolidays(Pages):
    """RUN-11 and G59: the list ends with 2029. No date after it is guessed, and only that date waits."""
    ENDS = "The list of bank holidays ends on 31 December 2029. Please ask the Payments Manager for the next year. It must be added here too."
    MISSING = "There is no rule yet for 1 January 2030: bank holidays in England"

    def setUp(self):
        super().setUp()
        documents = mock.patch("app.library.problems", return_value=[])
        documents.start()
        self.addCleanup(documents.stop)

    def complete(self, *answers):
        """PA-03 with papers that are in date at the end of 2029."""
        papers = json.loads(PRACTICE.read_text(encoding="utf-8"))["PA-03"]["papers"]
        new = {"issue_date": "2029-12-01", "expiry_date": "2035-01-01"}
        return self.case(3, *answers, crm={"papers": [paper | {key: value for key, value in new.items() if paper[key]} | {"read": {key: new.get(key, value) for key, value in paper["read"].items()}} for paper in papers]})

    def test_the_head_is_told_6_months_before(self):
        for day, there in (date(2029, 6, 29), False), (date(2029, 6, 30), True), (date(2030, 1, 10), True):
            self.day = day
            with self.subTest(day):
                self.assertEqual([self.ENDS in self.home(name) for name in ("headnewbusiness", "newbusiness")], [there, False])

    def test_only_the_date_waits(self):
        self.day = date(2029, 12, 28)
        self.case(12, CHECKING)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2029-12-28")])
        self.assertIn(self.MISSING, self.page("newbusiness"))
        self.assertNotIn("There is no rule yet", self.page("service"))
        self.complete(APPROVED)
        self.assertEqual(self.stage("AP-0003"), "Open")
        self.assertIn(self.MISSING, self.home())
        second = self.sign_in("headnewbusiness").get("/done-by-the-ai")
        self.assertEqual(second.status_code, 200)

    def test_a_complete_application_goes_on_without_its_date_due(self):
        self.day = date(2029, 12, 28)
        self.complete(CHECKING)
        self.assertEqual((self.stage(), self.application("AP-0002")["due_on"]), ("Being checked", None))
        self.assertIn(self.MISSING, self.page("newbusiness"))
        self.assertIn(self.MISSING, self.sign_in("newbusiness").get("/applications").text)
        self.assertNotRegex(self.page("mlro"), "Not complete yet|There is no rule yet")

    def test_a_second_check_without_a_day(self):
        self.case(1, APPROVED)
        with self.parts.database.change() as db:
            db.execute("UPDATE ai_saves SET saved_on = '2029-12-31 10:00:00'")
        page = self.sign_in("headnewbusiness").get("/done-by-the-ai")
        self.assertEqual((page.status_code, self.MISSING in page.text), (200, True))
        self.assertNotIn(self.MISSING, self.sign_in("headcompliance").get("/done-by-the-ai").text)

    def test_with_the_days_of_the_next_year(self):
        self.day = date(2029, 12, 28)
        self.case(12, CHECKING)
        self.complete(CHECKING)
        self.add_value("bank_holidays_england", "2030-01-01", ["2030-01-01"])
        steps.run_once(self.parts)
        for text in self.home("headnewbusiness"), self.page("newbusiness"), self.page("newbusiness", "AP-0003"):
            self.assertNotRegex(text, "bank holidays|There is no rule yet")
        self.assertIn("The next reminder goes out on Monday 7 January", self.page("newbusiness"))
        self.assertEqual(self.application("AP-0003")["due_on"], "2030-01-07")


class TheList(Pages):
    def test_days_waiting_count_from_the_day_it_came_in(self):
        """PAG-08 and G58"""
        self.take(12)
        self.case(23, CHECKING)
        self.case(1, APPROVED)
        for step in range(2):
            self.day = date(2027, 1, 14)
            if step:
                self.days((1, 14), (1, 14))  # a message goes out to the first one
            rows = re.findall(r"<tr><td><a[^>]*>(AP-\d+)</a></td>(.*?)</tr>", self.sign_in("newbusiness").get("/applications").text)
            days = {number: re.findall(r"<td>(.*?)</td>", cells)[-2] for number, cells in rows}
            self.assertEqual([days[number] for number in ("AP-0002", "AP-0003", "AP-0004")], ["10", "10", ""])
        self.assertGreater(len(self.sent("AP-0002")), 1)

    def test_late_ones_first_with_what_we_wait_for(self):
        self.case(1, CHECKING)
        self.on(12)
        self.case(12, CHECKING)
        page = self.sign_in("newbusiness").get("/applications").text
        self.assertLess(page.index("AP-0002"), page.index("AP-0001"))
        self.assertIn("Late", page)
        self.assertIn("The checks", page)
        self.assertIn("Photo ID and 4 other things", page)
        self.assertNotIn("Late", self.sign_in("service").get("/applications").text)  # no due date is shown to them in this time

    def test_replies_stand_beside_the_messages(self):
        self.case(12, CHECKING)
        self.parts.crm.add_contact("FW3012", dict(contact_id="C900", client_id="FW3012", date="2027-01-05", how="Email", direction="From client", what_was_said="Here is my passport.", reason="New client"))
        self.on(6)
        for name in ("newbusiness", "mlro"):
            page = self.page(name)
            self.assertIn("5 January 2027: The client wrote to us", page, name)
            self.assertLess(page.index("5 January 2027: The client"), page.index("4 January 2027: M1"))


if __name__ == "__main__":
    unittest.main()
