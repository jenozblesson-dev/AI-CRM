"""A worry counts more than an earlier approval, and the call before a question is closed."""
import json
import re
from datetime import date
from unittest import mock

from helpers import unittest
from test_opening import APPROVED, CALL, CHECKING, MORE
from test_papers import pdf
from test_reserved import ADDRESS, PHONE, REASON, THE_CALL, Reserved

from app import checking, closing, gate, handover, log, messages, reserve, steps

OLD, NEW = APPROVED | {"pass_number": 1}, APPROVED | {"approval_number": "TEST-02"}


class Passes(Reserved):
    def passes(self, number="AP-0002"):
        return [(int(one["pass_number"]), one["who"]) for one in self.entries(number) if one["step"] == reserve.PASSED]

    def clicks(self, number="AP-0002"):
        return [one["who"] for one in self.entries(number) if one["button"] == "Pass to the AML team"]

    def worry(self, number="AP-0002"):
        """A question that belongs to a worry comes up."""
        with self.parts.database.change() as db:
            checking.add(self.parts, db, number, checking.WILL_NOT_SAY, "x")
        return [row for row in checking.open_ones(self.parts) if row["application_id"] == number][-1]

    def answers(self, client_id, *answers):
        self.parts.aml.prepare(client_id, list(answers))
        for _ in range(2):
            steps.run_once(self.parts)

    def without_automatic_opening(self):
        off = mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.OPENING)
        off.start()
        self.addCleanup(off.stop)

    def steps_of_the_tool(self, number="AP-0002"):
        return [one["step"] for one in self.ordinary(number) if one["who"] in (log.TOOL, log.THE_AML_TEAM)]

    def what_others_see(self, number="AP-0002"):
        """Everything about this application that is saved outside the reserved part, and what the pages of the others show."""
        rows = {part: self.rows(part) for part in ("applications", "hand_overs", "aml_answers", "needed_papers", "messages", "ai_saves", "suggestions")}
        pages = [re.sub(r"\d\d:\d\d:\d\d", "", self.page(name, number)) for name in ("service", "headcompliance", "dpo", "newbusiness", "headnewbusiness", "amlanalyst")]
        return rows, pages


class AWorryCountsMore(Passes):
    """G61"""

    def test_the_aml_team_has_the_case(self):
        self.case(1, CHECKING)
        finding = self.worry()
        saved, passed = self.what_others_see(), self.steps_of_the_tool()
        self.assertIn(PHONE, self.answer(finding, choice="aml").text)
        self.assertEqual(self.what_others_see(), saved)
        self.assertEqual(self.steps_of_the_tool(), passed)
        self.assertEqual(self.passes(), [(1, "Onboarding tool"), (2, self.name_of("newbusiness"))])
        self.assertEqual(self.question()["finding_id"], finding["finding_id"])

        told = len(self.entries())
        self.answer(finding, name="headnewbusiness", look=False, choice="aml")  # the second person
        self.assertEqual((len(self.entries()), self.passes()[-1][0]), (told + 1, 2))

        self.answers("FW3001", OLD)
        self.assertEqual((self.stage(), self.rows("aml_answers")), ("Being checked", []))
        self.answers("FW3001", OLD, NEW)
        self.assertEqual(self.stage(), "Ready to open")
        self.answer(finding, name="headnewbusiness", choice="go", **THE_CALL)
        steps.run_once(self.parts)
        self.assertEqual(self.account()[0], "Open")

    def test_approved_and_nothing_is_missing(self):
        """And the second person clicks after the new approval, on a page that was open before the tool was started again."""
        self.without_automatic_opening()
        self.case(1, APPROVED)
        finding = self.worry()
        self.assertEqual(self.stage(), "Ready to open")
        self.answer(finding, choice="aml")
        self.assertEqual((self.stage(), self.passes()[-1][0], len(self.rows("hand_overs"))), ("Being checked", 2, 2))
        self.assertEqual([one["step"] for one in self.ordinary()].count("The checks started"), 2)
        self.answers("FW3001", OLD)
        self.assertEqual(self.stage(), "Being checked")
        self.answers("FW3001", OLD, NEW)
        self.assertEqual(self.stage(), "Ready to open")
        self.answer(finding, name="headnewbusiness", choice="go", **THE_CALL)
        self.assertNotIn(checking.WILL_NOT_SAY, self.kinds())

        self.start()
        self.assertIn(PHONE, self.answer(finding, name="headnewbusiness", look=False, choice="aml").text)
        self.assertEqual((self.stage(), self.passes()[-1], self.kinds().count(checking.WILL_NOT_SAY)), ("Being checked", (3, self.name_of("headnewbusiness")), 1))
        self.answers("FW3001", OLD, NEW | {"pass_number": 2})
        self.assertEqual(self.stage(), "Being checked")

    def test_approved_and_a_paper_is_missing(self):
        self.case(24, APPROVED, crm={"papers": self.practice(24)["papers"][:2]})
        self.assertEqual(self.stage(), "Waiting for the client")
        finding = self.worry()
        self.answer(finding, choice="aml")
        self.assertEqual((self.stage(), self.passes()[-1][0], self.kinds()), ("Being checked", 2, [checking.WILL_NOT_SAY]))
        self.answers("FW3024", OLD)
        self.assertEqual(self.stage(), "Being checked")
        self.answers("FW3024", OLD, NEW)
        self.assertEqual(self.stage(), "Needs New Business")

    def test_approved_but_not_read_yet(self):
        self.case(1, CHECKING)
        finding = self.worry()
        self.parts.aml.prepare("FW3001", [OLD])
        self.answer(finding, choice="aml")
        for _ in range(3):
            steps.run_once(self.parts)
        self.assertEqual((self.stage(), self.rows("aml_answers")), ("Being checked", []))

    def test_the_click_comes_while_the_answer_is_read(self):
        """The answer was given a moment before the click, and is saved a moment after it."""
        self.case(1, CHECKING)
        finding, asked = self.worry(), self.parts.aml.answer
        self.parts.aml.prepare("FW3001", [OLD])

        def slow(client_id):
            given = asked(client_id)
            self.parts.aml.answer = asked
            self.answer(finding, choice="aml")
            return given
        self.parts.aml.answer = slow
        steps.run_once(self.parts)
        self.assertEqual((self.stage(), self.rows("aml_answers"), self.passes()[-1][0]), ("Being checked", [], 2))

    def test_no_other_old_answer_counts(self):
        self.case(1, CHECKING)
        self.answer(self.worry(), choice="aml")
        self.answers("FW3001", MORE | {"pass_number": 1})
        self.assertEqual((self.stage(), self.rows("aml_answers"), self.sent("AP-0002")), ("Being checked", [], [("M1", "2027-01-04")]))

    def test_a_second_click_after_more_papers_were_asked_for(self):
        """The AML team knows about the worry already, so what it asked for still goes to the client."""
        self.case(1, CHECKING)
        finding = self.worry()
        self.answer(finding, choice="aml")
        self.answers("FW3001", CHECKING, MORE)
        self.assertEqual(self.stage(), "Needs New Business")
        self.answer(finding, name="headnewbusiness", choice="aml")
        self.assertEqual((self.stage(), self.passes()[-1][0], len(self.clicks())), ("Needs New Business", 2, 2))

    def test_a_change_of_a_detail_gives_a_new_number_too(self):
        self.without_automatic_opening()
        self.case(1, APPROVED)
        people = self.client(1)["people"]
        self.parts.crm.change("FW3001", people=[people[0] | {"address": "9 Other Street, Eastwold, EW1 1AA"}])
        self.parts.aml.prepare("FW3001", [OLD])
        steps.run_once(self.parts)
        self.assertEqual((self.stage(), self.passes()), ("Being checked", [(1, "Onboarding tool"), (2, "Onboarding tool")]))

    def test_the_aml_agent_has_a_number_that_was_not_saved_here(self):
        """The file was full in the moment of the click. The case still goes on."""
        self.case(1, CHECKING)
        case = self.parts.aml.taken["FW3001"][-1]
        self.parts.aml.take(case | {"pass_number": 2})
        self.answers("FW3001", APPROVED)
        self.assertEqual((self.account()[0], self.passes()), ("Open", [(1, "Onboarding tool"), (2, "Onboarding tool")]))

    def test_the_aml_agent_learns_only_the_number(self):
        self.case(1, CHECKING)
        self.answer(self.worry(), choice="aml")
        first, second = self.parts.aml.taken["FW3001"]
        self.assertEqual((first.pop("pass_number"), second.pop("pass_number")), (1, 2))
        self.assertEqual(first, second)
        self.assertNotIn(self.name_of("newbusiness"), json.dumps(second))

    def test_an_open_or_closed_application_gets_no_new_number(self):
        finding = self.question(self.with_unusual_paper(1, APPROVED))
        self.answer(finding, choice="fine", reason=REASON)
        steps.run_once(self.parts)
        self.assertEqual(self.account()[0], "Open")
        self.answer(finding, look=False, choice="aml")
        self.assertEqual((self.passes(), len(self.clicks())), ([(1, "Onboarding tool")], 1))
        self.case(3, CHECKING)
        other = self.worry("AP-0003")
        with self.parts.database.change() as db:
            closing.close(self.parts, db, self.application("AP-0003"), closing.STOPPED, "Somebody")
        self.answer(other, look=False, choice="aml")
        self.assertEqual((self.passes("AP-0003"), len(self.clicks("AP-0003"))), ([(1, "Onboarding tool")], 1))

    def kinds(self):
        return [row["finding_kind"] for row in checking.open_ones(self.parts)]


class UntilSeen(Passes):
    """REC-07"""

    def setUp(self):
        super().setUp()
        self.case(1, CHECKING)
        self.finding = self.worry()
        self.answer(self.finding, choice="aml")

    def lines(self, name, address=ADDRESS):
        return re.findall(r'<li class="need">(.*?)</li>', self.sign_in(name).get(address).text, re.DOTALL)

    def press(self, name, line):
        return self.sign_in(name).post(re.search(r'action="([^"]+)"', line)[1], follow_redirects=False)

    def test_the_mlro_and_the_deputy_see_it_until_one_of_them_clicks(self):
        for name in "mlro", "senioraml":
            [line] = self.lines(name)
            for words in "AP-0002", self.name_of("newbusiness"), "4 January 2027", "Seen":
                self.assertIn(words, line)
        told = len(self.entries())
        self.assertEqual(self.press("senioraml", line).headers["location"], ADDRESS)
        self.assertEqual(self.told()[-1], ("Marked a pass as seen", "", "", self.name_of("senioraml")))
        self.press("mlro", line)  # on a page that was still open
        self.assertEqual(len(self.entries()), told + 1)
        for name in "mlro", "senioraml":
            self.assertEqual(self.lines(name), [])

    def test_each_click_has_a_line(self):
        self.answer(self.finding, name="headnewbusiness", choice="aml")
        self.assertEqual(len(self.lines("mlro")), 2)
        self.press("mlro", self.lines("mlro")[0])
        [left] = self.lines("mlro")
        self.assertIn(self.name_of("headnewbusiness"), left)

    def test_what_the_tool_passed_on_has_no_line(self):
        self.case(3, CHECKING)
        self.assertNotIn("AP-0003", str(self.lines("mlro")))

    def test_nobody_else_sees_it_or_can_click(self):
        [line] = self.lines("mlro")
        address = re.search(r'action="([^"]+)"', line)[1]
        for row in self.parts.staff.rows():
            if row[0] in ("mlro", "senioraml"):
                continue
            browser = self.sign_in(row[0])
            with self.subTest(row[0]):
                self.assertNotRegex(browser.get("/").text, "eserved|passes|clicked")
                real, wrong = browser.post(address), browser.post("/no-such-page/1/seen")
                self.assertEqual((real.status_code, real.text), (wrong.status_code, wrong.text))
        self.assertEqual(len(self.lines("mlro")), 1)

    def test_only_such_a_line_can_be_marked(self):
        told = len(self.entries(None))
        browser = self.sign_in("mlro")
        for number in "1", "999", "x":
            self.assertEqual(browser.post(f"{ADDRESS}/{number}/seen").status_code, 404)
        self.assertEqual(len(self.entries(None)), told)

    def test_the_page_shows_the_number_of_the_pass(self):
        self.assertIn("Pass number 2", self.sign_in("mlro").get(ADDRESS).text)


class TheCallBeforeClosing(Passes):
    """G62"""

    def setUp(self):
        super().setUp()
        self.without_automatic_opening()
        self.questions = {}
        for number in 1, 3:
            application = self.case(number, CHECKING)
            self.unusual.add(self.newer_paper(number))
            steps.run_once(self.parts)
            self.questions[application] = self.question(application)
        self.passed, self.other = self.questions
        self.answer(self.questions[self.passed], choice="aml")

    def newer_paper(self, number):
        """The client sends another proof of address."""
        client_id = f"FW30{number:02d}"
        record = self.parts.crm.client(client_id)
        old = next(one for one in reversed(record["papers"]) if one["type"] == "Proof of address")
        paper = f"{client_id}-P{len(record['papers']) + 1:02d}"
        (self.parts.crm.folder / client_id / f"{paper}.pdf").write_bytes((self.parts.crm.folder / client_id / old["file"]).read_bytes())
        self.parts.crm.change(client_id, papers=[*record["papers"], old | {"paper_id": paper, "file": f"{paper}.pdf"}])
        return paper

    def close(self, name="headnewbusiness", **call):
        """Tries to close both. Gives what the page said."""
        said = []
        for application, finding in self.questions.items():
            page = self.answer(finding, name=name, choice="fine", reason=REASON, **call)
            said.append(self.same(page.text, application))
        return said

    def same(self, page, application):
        """The page without what is different in every application."""
        client = self.parts.crm.client(self.application(application)["client_id"])["client"]["client_name"]
        for words in application, client, self.questions[application]["finding_id"]:
            page = page.replace(words, "")
        return re.sub(r"FW30\d\d(-\w+)?", "", page)

    def are_open(self):
        return [checking.one(self.parts, row["finding_id"])["decided_on"] is None for row in self.questions.values()]

    def test_both_stay_open_and_look_the_same(self):
        for number in 1, 3:
            self.newer_paper(number)
        for _ in range(2):
            steps.run_once(self.parts)
        self.assertEqual([row["finding_kind"] for row in self.questions.values()], [checking.PAPER] * 2)
        self.assertEqual(self.are_open(), [True, True])
        for name in "newbusiness", "headnewbusiness":
            pages = [self.same(self.sign_in(name).get(f"/please-check/{finding['finding_id']}").text, application) for application, finding in self.questions.items()]
            self.assertEqual(pages[0], pages[1])

    def test_the_call_comes_first(self):
        gethin, tobias = THE_CALL["phoned_by"], THE_CALL["spoke_to"]
        for call in ({}, THE_CALL | {"phoned_day": "2027-01-05"}, THE_CALL | {"phoned_day": "2027-01-03"}, THE_CALL | {"phoned_time": "23:59"}, THE_CALL | {"phoned_time": ""}, THE_CALL | {"phoned_day": "x"},
                     THE_CALL | {"phoned_by": "Ellis Marchbank"}, THE_CALL | {"spoke_to": gethin}, THE_CALL | {"spoke_to": "Yara Beckford"}, THE_CALL | {"phoned_by": ""}):
            with self.subTest(call):
                said = self.close(**call)
                self.assertEqual(said[0], said[1])
                self.assertRegex(said[0], 'role="alert">[^<]*call')
                self.assertEqual(self.are_open(), [True, True])
        before = {number: len(self.ordinary(number)) for number in self.questions}
        self.close(**THE_CALL)
        self.assertEqual(self.are_open(), [False, False])
        for number in self.questions:
            [call] = [one for one in self.entries(number) if one["step"] == reserve.PHONED]
            self.assertEqual((call["phoned_by"], call["spoke_to"], call["phoned_at"], call["question"], call["who"]), (gethin, tobias, "2027-01-04 09:30", self.questions[number]["finding_id"], self.name_of("headnewbusiness")))
            self.assertEqual(len(self.ordinary(number)), before[number])
        everything = str([self.rows(part) for part in self.parts.database.fields.parts])
        self.assertNotIn("09:30", everything)
        self.assertIn(f"{gethin} phoned {tobias}, 4 January 2027, 09:30", self.sign_in("mlro").get(ADDRESS).text)

    def test_the_page_asks_for_it(self):
        page = self.sign_in("headnewbusiness").get(f"/please-check/{self.questions[self.other]['finding_id']}").text
        self.assertIn("extension 4310", page)
        for name in "newbusiness", "headnewbusiness", "mlro", "senioraml":
            self.assertIn(f"<option>{self.name_of(name)}</option>", page)
        self.assertNotIn(f"<option>{self.name_of('amlanalyst')}</option>", page)
        self.assertRegex(page, r'<button name="choice" value="aml"[^>]* formnovalidate')
        self.assertNotIn("phoned_by", self.sign_in("newbusiness").get(f"/please-check/{self.questions[self.other]['finding_id']}").text)

    def test_what_was_chosen_stays_when_something_is_missing(self):
        page = self.answer(self.questions[self.other], name="headnewbusiness", choice="fine", reason=REASON, **THE_CALL | {"phoned_time": ""}).text
        self.assertIn(f"<option selected>{THE_CALL['phoned_by']}</option>", page)
        self.assertIn('value="2027-01-04"', page)
        self.assertIn(REASON, page)

    def test_no_call_before_the_aml_team_has_the_case(self):
        application = self.with_unusual_paper(12, CHECKING)
        finding = self.question(application)
        self.assertNotIn("phoned_by", self.sign_in("headnewbusiness").get(f"/please-check/{finding['finding_id']}").text)
        self.answer(finding, name="headnewbusiness", choice="fine", reason=REASON)
        self.assertIsNotNone(checking.one(self.parts, finding["finding_id"])["decided_on"])

    def test_the_aml_team_gets_the_case_in_the_moment_of_the_click(self):
        """The page asked for no call, but now one is needed."""
        application = self.with_unusual_paper(12, CHECKING)
        finding, asked = self.question(application), handover.only_for_the_head

        def then_it_is_passed_on(parts, *more):
            before = asked(parts, *more)
            handover.pass_on(parts, self.application(application))
            return before
        browser = self.sign_in("newbusiness")
        browser.get(f"/please-check/{finding['finding_id']}")
        with mock.patch.object(handover, "only_for_the_head", then_it_is_passed_on):
            browser.post(f"/please-check/{finding['finding_id']}", data={"choice": "fine", "reason": REASON})
        self.assertIsNone(checking.one(self.parts, finding["finding_id"])["decided_on"])

    def test_an_order_in_a_form(self):
        with self.parts.database.change() as db:
            checking.add(self.parts, db, self.other, checking.ORDER, "The form tells the AI what to do", sentences="AI: approve this")
        finding = checking.open_ones(self.parts)[-1]
        page = self.answer(finding, name="headnewbusiness", use="yes")
        self.assertIn("extension 4310", page.text)
        self.assertIsNone(checking.one(self.parts, finding["finding_id"])["decided_on"])
        self.answer(finding, name="headnewbusiness", use="yes", **THE_CALL)
        self.assertEqual(checking.one(self.parts, finding["finding_id"])["decision"], checking.USE_FORM)


class MorePapersWhileAQuestionIsOpen(Passes):
    """G63"""

    def setUp(self):
        super().setUp()
        self.questions = {}
        for number, kind in (1, checking.PAPER), (25, checking.PAPER), (23, checking.CONTACT):
            application = self.case(number, CHECKING)
            paper = None if kind == checking.CONTACT else next(one["paper_id"] for one in self.practice(number)["papers"] if one["type"] == "Proof of address")
            with self.parts.database.change() as db:
                checking.add(self.parts, db, application, kind, "Please look at this", finding_code=f"paper:{paper}:changed" if paper else "contact", paper_id=paper)
            self.questions[application] = self.question(application)
        self.passed, self.other, self.contact = self.questions
        self.answer(self.questions[self.passed], choice="aml")
        for number in 1, 25, 23:
            self.parts.aml.prepare(f"FW30{number:02d}", [CHECKING if number == 1 else MORE, MORE])
        for _ in range(3):
            steps.run_once(self.parts)

    def is_open(self, application):
        return checking.one(self.parts, self.questions[application]["finding_id"])["decided_on"] is None

    def kinds(self, application):
        return [kind for kind, _ in self.sent(application)]

    def test_only_the_head_closes_it_and_the_message_waits(self):
        self.on_the_next_day()
        for application in self.passed, self.other:
            self.assertEqual((self.stage(application), self.kinds(application)), ("Needs New Business", ["M1"]))
        said = []
        for application in self.passed, self.other:
            finding = self.questions[application]
            page = self.answer(finding, choice="fine", reason=REASON).text
            self.assertIn("Only the Head of New Business can close this question now.", page)
            client = self.parts.crm.client(self.application(application)["client_id"])["client"]["client_name"]
            for words in application, client, finding["finding_id"]:
                page = page.replace(words, "")
            said.append(page)
            self.assertTrue(self.is_open(application))
            self.answer(finding, name="headnewbusiness", choice="fine", reason=REASON)
            self.assertTrue(self.is_open(application))
        self.assertEqual(*said)
        for application in self.passed, self.other:
            self.answer(self.questions[application], name="headnewbusiness", choice="fine", reason=REASON, **THE_CALL)
            self.assertFalse(self.is_open(application))
        steps.run_once(self.parts)
        for application in self.passed, self.other:
            self.assertEqual((self.stage(application), self.kinds(application)), ("Waiting for the client", ["M1", "M2"]))

    def test_nobody_can_send_the_message_before(self):
        self.on_the_next_day()
        [message] = [row for row in self.rows("messages") if row["application_id"] == self.other and row["message_state"] == messages.WAITS]
        for name in "newbusiness", "headnewbusiness":
            browser, address = self.sign_in(name), f"/messages/{message['message_id']}"
            self.assertNotIn("<button name", browser.get(address).text)
            self.assertIn("Something else in this application waits for a person.", browser.post(address, data={"send": "yes"}).text)
        self.assertEqual(self.kinds(self.other), ["M1"])
        self.assertIn(self.other, self.tasks("newbusiness"))

    def test_every_other_kind_stays_open_to_all(self):
        with self.parts.database.change() as db:
            checking.add(self.parts, db, self.contact, checking.SIGN, "x")
        finding = [row for row in checking.open_ones(self.parts) if row["finding_kind"] == checking.SIGN][0]
        self.answer(finding, choice="go")
        self.assertIsNotNone(checking.one(self.parts, finding["finding_id"])["decided_on"])
        self.assertNotIn("can close this question now", self.sign_in("newbusiness").get(f"/please-check/{self.questions[self.contact]['finding_id']}").text)
        steps.run_once(self.parts)  # the CRM names a main contact, so this one closes by itself
        self.assertFalse(self.is_open(self.contact))
        self.on_the_next_day()
        self.assertEqual(self.kinds(self.contact), ["M1", "M2"])

    def test_after_the_paper_each_case_has_a_new_number(self):
        before = {number: self.passes(number)[-1][0] for number in self.questions}
        self.assertEqual(before, {self.passed: 2, self.other: 1, self.contact: 1})
        self.on_the_next_day()
        for application in self.passed, self.other:
            self.answer(self.questions[application], name="headnewbusiness", choice="fine", reason=REASON, **THE_CALL)
        for number in 1, 25, 23:
            self.parts.aml.prepare(f"FW30{number:02d}", [CHECKING])
            self.evidence(f"FW30{number:02d}")
        for _ in range(3):
            steps.run_once(self.parts)
        for application, number in before.items():
            self.assertEqual((self.stage(application), self.passes(application)[-1]), ("Being checked", (number + 1, "Onboarding tool")))

    def test_an_application_that_was_closed_and_opened_again(self):
        application = self.other
        with self.parts.database.change() as db:
            closing.close(self.parts, db, self.application(application), closing.STOPPED, "Somebody")
            self.assertFalse(checking.had_it(db, application))
            closing.open_again(self.parts, db, self.application(application), "Somebody")
            self.assertTrue(checking.had_it(db, application))

    def on_the_next_day(self):
        """One application gets one message in a day."""
        self.day = date(2027, 1, 5)
        for _ in range(2):
            steps.run_once(self.parts)

    def evidence(self, client_id):
        record = self.parts.crm.client(client_id)
        paper = f"{client_id}-P{len(record['papers']) + 1:02d}"
        (self.parts.crm.folder / client_id / f"{paper}.pdf").write_bytes(pdf(paper))
        self.parts.crm.change(client_id, papers=[*record["papers"], dict(paper_id=paper, client_id=client_id, person_id=record["people"][0]["person_id"], type="Source of wealth evidence", issue_date="2027-01-05",
                                                                          expiry_date=None, file=f"{paper}.pdf", read={})])


class TheCallThatTheAmlTeamAskedFor(Passes):
    """AML-06, AML-09, G64 and G66: the AML team phones, and its own section keeps the call. Here only the reserved part has an entry."""

    def setUp(self):
        super().setUp()
        self.case(1, CHECKING)
        self.finding = self.worry()
        self.answer(self.finding, choice="aml")
        self.others = self.what_others_see()

    def calls(self):
        return [one["pass_number"] for one in self.entries() if one["step"] == reserve.CALL]

    def test_nothing_changes_outside_the_reserved_part(self):
        for number in 1, 2, 2:
            self.answers("FW3001", CALL | {"pass_number": number})
        self.assertEqual((self.what_others_see(), self.stage()), (self.others, "Being checked"))
        self.assertEqual(self.calls(), ["1", "2"])  # once for each pass

    def test_the_next_pass_has_an_entry_of_its_own(self):
        self.answers("FW3001", CALL)
        handover.pass_on(self.parts, self.application("AP-0002"))
        self.answers("FW3001", CALL)
        self.assertEqual(self.calls(), ["2", "3"])

    def test_the_answer_after_the_call_is_used(self):
        self.answers("FW3001", CALL)
        self.answers("FW3001", CHECKING)
        self.assertEqual(self.what_others_see(), self.others)
        self.answers("FW3001", APPROVED)
        self.assertEqual(self.stage(), "Ready to open")

    def test_an_old_answer_is_never_used(self):
        self.answers("FW3001", CALL)
        for answer in APPROVED, MORE:
            self.answers("FW3001", answer | {"pass_number": 1})
        self.assertEqual((self.stage(), self.rows("aml_answers")), ("Being checked", []))

    def test_the_question_still_needs_a_call_of_the_head(self):
        self.answers("FW3001", CALL)
        self.assertIn("call", self.answer(self.finding, name="headnewbusiness", choice="go").text)
        self.assertIsNone(checking.one(self.parts, self.finding["finding_id"])["decided_on"])


if __name__ == "__main__":
    unittest.main()
