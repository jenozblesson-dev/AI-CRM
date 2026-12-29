"""A complete case goes to the AML team, and an approved account opens."""
import json
import re
from datetime import date
from unittest import mock

from helpers import PRACTICE, unittest
from test_checking import RIGHT, PretendModel
from test_closing import Closing
from test_papers import pdf, sheet

from app import access, aml, checking, gate, library, opening, products, rules, steps

APPROVED = {"answer": "Approved", "approval_number": "TEST-01"}
MORE = {"answer": "More papers needed", "papers": ["Source of wealth evidence"]}
CALL, CHECKING = {"answer": "Phone the AML team"}, {"answer": "Being checked"}
OPEN = ("Open", "2027-01-04", "Open")
WROTE = "We wrote about the application. Ask New Business."
SINCE = "Being checked since 4 January 2027. We go on when the checks are done."
IN_PROGRESS = "is in progress. New Business can answer questions about it."


class WithTheAmlTeam(Closing):
    with_aml_team = True

    def case(self, number, *answers, **more):
        self.parts.aml.prepare(f"FW30{number:02d}", list(answers))
        return self.take(number, **more)

    def account(self, number="AP-0002"):
        row = self.application(number)
        return row["stage"], row["opened_on"], self.parts.crm.client(row["client_id"])["client"]["status"]

    def checks(self):
        return [row["what"] for row in checking.open_ones(self.parts) if row["finding_kind"] == "Opening check"]

    def page(self, name, number="AP-0002"):
        return self.sign_in(name).get(f"/applications/{number}").text


class ThePracticeApplications(WithTheAmlTeam):
    def test_at_the_end_of_4_january(self):
        """All 26 with the prepared answers of the stand-in: stage, date opened and charge."""
        prepared, expected = json.loads(PRACTICE.read_text(encoding="utf-8")), sheet("Applications")
        for row in expected:
            if row["No."] != "PA-02":
                self.case(int(row["No."][3:]), *prepared[row["No."]]["aml_answers"])
        numbers = {row["client_id"]: row for row in self.rows("applications")}
        charges = {row["client_id"]: row["opening_charge"] for row in self.rows("ready_for_core_admin")}
        for row in expected:
            if row["No."] != "PA-02":
                with self.subTest(row["No."]):
                    ours, client_id = numbers[row["Client ID"]], row["Client ID"]
                    self.assertEqual(ours["stage"], "Being checked" if row["No."] == "PA-26" else row["Stage at the end of 4 January"].replace("With the AML team", "Being checked"))  # the list was written with the earlier words
                    is_open = ours["stage"] == "Open"
                    self.assertEqual((ours["opened_on"], client_id in charges), ("2027-01-04", True) if is_open else (None, False))
                    if is_open:
                        self.assertEqual(charges[client_id], int(row["Opening charge (pounds)"] or 0))
                    first = [kind for kind, _ in self.sent(ours["application_id"])]
                    self.assertEqual(first, ["M1", "M6"] if is_open else [] if row["No."] in ("PA-16", "PA-17", "PA-18", "PA-19", "PA-20", "PA-21", "PA-22") else ["M1"])


class PassingOn(WithTheAmlTeam):
    def test_no_national_insurance_number_message_or_support_note_is_passed_on(self):
        """AML-02 and G13"""
        self.case(1, CHECKING, crm={"support_notes": [{"support": "Letters in large print"}]})
        [case] = self.parts.aml.taken["FW3001"]
        self.assertEqual(set(case), {"application_id", "client_id", "pass_number", "client", "people", "papers"})
        self.assertFalse(re.search(r"QQ|insurance|large print|mail\.example|M000", json.dumps(case)))
        self.assertEqual(self.rows("form_details")[0]["ni_number"][:2], "QQ")
        self.assertEqual((case["client"]["amount"], [one["type"] for one in case["papers"]]), (self.client(1)["client"]["amount"], [one["type"] for one in self.client(1)["papers"] if one["type"] != "Application form"]))

    def test_a_passport_number_and_an_account_number_are_in_no_file(self):
        """G14: both stand on the papers, and the CRM's link gives them too. Only the CRM keeps its papers."""
        passport, account = "512893047", "40718226"
        record = json.loads(PRACTICE.read_text(encoding="utf-8"))["PA-01"]
        papers = [paper | {"read": paper["read"] | more} for paper, more in zip(record["papers"], ({}, {"passport_number": passport}, {"account_number": account}))]
        self.parts.aml.prepare("FW3001", [APPROVED])
        with mock.patch.object(steps, "run_once"):
            client_id = self.add_practice_client(1, papers=papers)
        for place, words in (1, f"Passport number {passport}"), (2, f"Bank statement, account number {account}"):
            (self.parts.crm.folder / client_id / papers[place]["file"]).write_bytes(pdf("Tamsin Orchardleigh", words))
        self.model = self.parts.ask = PretendModel(RIGHT["PA-01"])
        steps.run_once(self.parts)
        self.assertEqual(self.account(), OPEN)
        for name in "newbusiness", "service", "headcompliance":
            self.assertNotRegex(self.page(name), f"{passport}|{account}")
        ours = [file for file in self.folder.rglob("*") if file.is_file() and "crm-stand-in" not in file.parts]
        self.assertTrue(any(file.name == "onboarding.sqlite" for file in ours))
        for file in ours:
            for number in passport, account:
                self.assertNotIn(number.encode(), file.read_bytes(), file.name)
        self.assertNotRegex(json.dumps(self.parts.aml.taken), f"{passport}|{account}")

    def test_it_happens_once(self):
        self.case(1, CHECKING)
        for _ in range(3):
            steps.run_once(self.parts)
        self.assertEqual((len(self.parts.aml.taken["FW3001"]), len(self.rows("hand_overs"))), (1, 1))

    def test_the_aml_agent_lost_the_case(self):
        self.case(1, CHECKING)
        self.parts.aml.passes.clear()
        steps.run_once(self.parts)
        self.assertEqual((len(self.rows("hand_overs")), self.parts.aml.answer("FW3001").answer), (1, "Being checked"))

    def test_no_trace_in_the_lines_about_the_ai(self):
        self.case(23, CHECKING)
        self.assertEqual([row["what_was_done"] for row in self.rows("ai_saves") if row["client_id"] == "FW3023" and row["job"] != "ONB-4"], ["Sent M1: We have your application"])

    def test_nothing_is_sent_while_the_aml_team_has_the_case(self):
        """MSG-10"""
        self.case(23, CHECKING)
        self.case(24, CHECKING)
        self.days((1, 5), (2, 5))
        for number in "AP-0002", "AP-0003":
            self.assertEqual((self.sent(number), self.stage(number)), ([("M1", "2027-01-04")], "Being checked"))

    def test_a_closed_company_goes_there_with_what_is_there(self):
        """AML-07"""
        client = json.loads(PRACTICE.read_text(encoding="utf-8"))["PA-24"]
        self.case(24, CHECKING, crm={"papers": client["papers"][:2]})
        self.assertEqual((self.sent("AP-0002"), self.stage()), ([("M1", "2027-01-04")], "Being checked"))
        self.assertTrue(self.missing())

    def test_an_approved_case_with_missing_papers_goes_on_waiting(self):
        client = json.loads(PRACTICE.read_text(encoding="utf-8"))["PA-24"]
        self.case(24, APPROVED, crm={"papers": client["papers"][:2]})
        self.assertEqual((self.stage(), self.account()[1]), ("Waiting for the client", None))
        steps.run_once(self.parts)
        self.assertEqual(self.stage(), "Waiting for the client")

    def test_every_case_shows_the_same_words(self):
        """AML-04 and G9"""
        self.case(1, CHECKING)
        self.case(23, CHECKING)
        for name in "newbusiness", "service", "headcompliance":
            texts = [self.page(name, number) for number in ("AP-0002", "AP-0003")]
            for text in texts:
                self.assertIn(SINCE if name == "newbusiness" else IN_PROGRESS, text)
            same = [re.sub(r"Tamsin Orchardleigh|Halvard Stokkerud|FW30\d\d(-\d)?|AP-000\d|<dd>.*?</dd>", "", text) for text in texts]
            self.assertEqual(re.sub(r'<div class="words">.*?</div>', "", same[0], flags=re.DOTALL), re.sub(r'<div class="words">.*?</div>', "", same[1], flags=re.DOTALL), name)


class PapersThatComeWhileTheFormIsRead(WithTheAmlTeam):
    def test_the_client_is_not_asked_for_what_has_just_arrived(self):
        """Seen on the laptop on 29 December 2026: the AI model reads a form for half a minute, and the proof of address was saved in that time."""
        self.parts.aml.prepare("FW3001", [CHECKING])
        client_id, read = self.add_practice_client(1, confirmed=True), self.parts.read
        *before, late = papers = self.parts.crm.client(client_id)["papers"]
        self.assertEqual(late["type"], "Proof of address")
        self.parts.crm.change(client_id, papers=before)

        def slow(file, client, *more):
            if client["client_id"] == client_id:
                self.parts.crm.change(client_id, papers=papers)
            return read(file, client, *more)
        self.parts.read, self.parts.ask = slow, PretendModel(RIGHT["PA-01"])
        steps.run_once(self.parts)
        self.assertEqual((self.missing(), self.stage()), ([], "Being checked"))
        self.assertNotIn("Proof of address", self.words("AP-0002"))


class MorePapers(WithTheAmlTeam):
    def evidence(self, client_id="FW3025", kind="Source of wealth evidence", **more):
        record = self.parts.crm.client(client_id)
        paper_id = f"{client_id}-P{len(record['papers']) + 1:02d}"
        (self.parts.crm.folder / client_id / f"{paper_id}.pdf").write_bytes(pdf(paper_id))
        self.parts.crm.change(client_id, papers=[*record["papers"], dict(paper_id=paper_id, client_id=client_id, person_id=record["people"][0]["person_id"], type=kind, issue_date="2027-01-05", expiry_date=None,
                                                                          file=f"{paper_id}.pdf", read={}) | more])

    def test_the_evidence_is_asked_for_and_passed_on(self):
        """AML-05 and PA-25"""
        self.case(25, MORE, APPROVED)
        self.assertEqual((self.stage(), self.sent("AP-0002")), ("Waiting for the client", [("M1", "2027-01-04")]))
        self.on(5)
        self.assertEqual(self.sent("AP-0002")[1:], [("M2", "2027-01-05")])
        self.assertIn("- Source of wealth evidence of Rosalind Achterberg: payslips", self.words("AP-0002"))
        self.evidence()
        self.on(6)
        self.assertEqual((self.account(), self.sent("AP-0002")[2:]), (("Open", "2027-01-06", "Open"), [("M6", "2027-01-06")]))
        self.assertEqual([len(case["papers"]) for case in self.parts.aml.taken["FW3025"]], [2, 3])  # without the application form

    def test_the_evidence_counts_also_when_the_crm_filed_it_for_the_client_and_no_person(self):
        """R08: the papers about the money often name no person, as in the practice set."""
        self.case(25, MORE, APPROVED)
        self.on(5)
        self.evidence(person_id=None)
        self.on(6)
        self.assertEqual((self.account(), self.sent("AP-0002")[-1]), (("Open", "2027-01-06", "Open"), ("M6", "2027-01-06")))

    def test_the_reminders_and_the_closing_come_as_for_every_paper(self):
        self.case(25, MORE, APPROVED)
        self.days((1, 5), (2, 4))
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-01-04"), ("M2", "2027-01-05"), ("M3", "2027-01-12"), ("M4", "2027-01-19"), ("M5", "2027-02-04")])

    def test_a_photo_id_is_a_new_row_that_the_portal_does_not_ask_for(self):
        """G46: no earlier row and no earlier mark changes."""
        self.case(25, MORE | {"papers": ["Photo ID", "Source of wealth evidence"]}, APPROVED)
        self.on(5)
        rows = [(row["type"], row["state"], row["ask_on_portal"], row["asked_by"]) for row in self.rows("needed_papers") if row["application_id"] == "AP-0002" and row["type"] in ("Photo ID", "Source of wealth evidence")]
        self.assertEqual(rows, [("Photo ID", "Right", "Yes", "The tool"), ("Photo ID", "Needed", "No", "The checks"), ("Source of wealth evidence", "Needed", "No", "The checks")])
        self.assertEqual(self.words("AP-0002").count("\n- "), 2)
        self.sign_in("newbusiness").post("/applications/AP-0002/not-on-the-portal", data={"type": "Photo ID", "person_id": "FW3025-1"})
        self.evidence(kind="Passport", expiry_date="2030-01-01")
        self.on(5)
        self.assertEqual(self.stage(), "Waiting for the client")
        self.evidence()
        self.on(6)
        self.assertEqual(self.stage(), "Open")

    def test_nobody_else_sees_that_a_paper_was_asked_for(self):
        """G12, ACC-07 and G49: for all others the page, the status and the entry in the CRM stay the same."""
        others = "service", "headcompliance"
        self.case(25, MORE | {"papers": ["Photo ID", "Source of wealth evidence"]}, APPROVED)
        self.case(12, CHECKING)
        self.on(5)
        for name in others:
            text = re.sub(r'<p class="note">.*?</p>', "", self.page(name))
            self.assertIn(IN_PROGRESS, text)
            self.assertNotRegex(text, "(?i)photo id|wealth|on the portal|payslips|one more paper|checks|waiting|QQ|First payment")
        self.assertIn("payslips", self.page("newbusiness"))
        self.assertEqual([self.client(number)["contacts"][-1]["what_was_said"] for number in (25, 12)], [WROTE] * 2)

    def test_the_rule_for_one_row(self):
        """ACC-07: the same for the pages, the answers and the spreadsheets of the CRM."""
        self.case(25, MORE, APPROVED)
        self.case(12, CHECKING)
        self.on(5)
        service, compliance, adviser = (access.JOBS[job] for job in ("Customer Services adviser", "Head of Compliance", "New Business adviser"))
        [row] = [row for row in self.rows("needed_papers") if row["asked_by"] == "The checks"]
        other = next(row for row in self.rows("needed_papers") if row["type"] == "Signed application form")
        for one, started in (row, True), (other, True):
            self.assertEqual([access.seen(may, "needed_papers", one, "Waiting for the client", started) for may in (service, compliance)], [None, None])
        self.assertEqual(access.seen(adviser, "needed_papers", row, "Waiting for the client", True), row)
        before = access.seen(service, "needed_papers", other, "Waiting for the client", False)
        self.assertEqual([before[key] for key in ("type", "person_id", "wrong", "paper_id", "asked_by")], ["One more paper. Ask New Business", None, None, None, None])
        application = self.application("AP-0002")
        for stage in "Being checked", "Waiting for the client", "Ready to open":
            shown = access.seen(service, "applications", application, stage, True)
            self.assertEqual((shown["stage"], shown["passed_on"], shown["due_on"], shown["complete_on"]), ("Application in progress", None, None, None))


class TheAmlAgentIsAway(WithTheAmlTeam):
    """AML-08"""
    AWAY = "The results of the checks cannot be fetched at the moment."

    def rounds(self, minutes):
        for _ in range(minutes):
            self.now += 60
            steps.run_once(self.parts)

    def away(self):
        self.tries = []

        def call(*given):
            self.tries.append(self.now)
            raise aml.NotReached
        stopped = mock.patch.multiple(self.parts.aml, take=call, answer=call)
        stopped.start()
        self.addCleanup(stopped.stop)
        return stopped

    def test_after_20_minutes_the_case_is_passed_on_once(self):
        stopped = self.away()
        self.case(1, APPROVED)
        self.assertEqual((self.stage(), self.parts.aml.taken), ("Being checked", {}))
        self.assertIn(SINCE, self.page("newbusiness"))
        self.rounds(20)
        self.assertEqual([round(later - earlier) for earlier, later in zip(self.tries, self.tries[1:])], [300] * 4)
        stopped.stop()
        self.rounds(6)
        self.assertEqual(([case["pass_number"] for case in self.parts.aml.taken["FW3001"]], self.account()), ([1], OPEN))
        self.assertEqual(len(self.rows("hand_overs")), 1)

    def test_new_business_reads_it_after_one_hour(self):
        self.away()
        self.case(1, APPROVED)
        self.rounds(59)
        self.assertNotIn(self.AWAY, self.tasks("newbusiness"))
        self.rounds(6)
        self.assertIn(self.AWAY, self.tasks("newbusiness"))
        for name in "service", "headcompliance", "mlro":
            self.assertNotIn(self.AWAY, self.tasks(name), name)

    def test_an_approved_account_does_not_open_before_it_was_asked_again(self):
        with mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.OPENING):
            self.case(1, APPROVED)
            finding = checking.open_ones(self.parts)[0]["finding_id"]
            stopped, browser = self.away(), self.sign_in("newbusiness")
            browser.get(f"/please-check/{finding}")
            self.assertIn(self.AWAY, browser.post(f"/please-check/{finding}", data={"choice": "open"}).text)
        self.rounds(3)
        self.assertEqual((self.account()[0], len(self.checks())), ("Ready to open", 1))
        stopped.stop()
        self.rounds(6)
        self.assertEqual(self.account(), OPEN)


class ACall(WithTheAmlTeam):
    def test_nobody_here_sees_that_a_call_is_asked_for(self):
        """AML-06 and PA-26: the AML team phones, and the page looks like that of every other case that is being checked."""
        self.case(26, CALL)
        self.case(23, CHECKING)
        for name in "newbusiness", "headnewbusiness", "service", "headcompliance", "mlro":
            pages = [re.sub(r"\s+|<dt>.*?</dt>|Silas Montrose|Halvard Stokkerud|FW30\d\d(-\w+)?|AP-000\d|<dd>.*?</dd>|<td>.*?</td>", "", re.sub(r'<div class="words">.*?</div>', "", self.page(name, number), flags=re.DOTALL)) for number in ("AP-0002", "AP-0003")]
            self.assertEqual(pages[0], pages[1], name)
            self.assertNotRegex(pages[0] + self.tasks(name), "(?i)phone the|extension 4310 before")
        self.assertEqual(self.tasks("newbusiness"), "")
        self.days((1, 5), (2, 10))
        self.assertEqual((self.sent("AP-0002"), self.stage()), ([("M1", "2027-01-04")], "Being checked"))

    def test_the_head_can_end_every_application_at_any_time(self):
        """The button is always there until the account is open, so it is no hint."""
        self.case(26, CALL)
        self.case(1, APPROVED)
        for number in "AP-0001", "AP-0002":
            address = f"/applications/{number}/did-not-go-ahead"
            self.assertEqual(self.sign_in("newbusiness").post(address).status_code, 404)
            self.assertNotIn("End this application", self.page("newbusiness", number))
            self.assertIn("End this application", self.page("headnewbusiness", number))
        self.assertNotIn("End this application", self.page("headnewbusiness", "AP-0003"))
        before = len(self.rows("ai_saves")) + len(self.rows("suggestions"))
        self.sign_in("headnewbusiness").post("/applications/AP-0002/did-not-go-ahead")
        self.assertEqual((self.state("AP-0002"), len(self.sent("AP-0002"))), (("Closed", "2027-01-04", "Did not go ahead", "Application closed"), 1))
        self.assertEqual(len(self.rows("ai_saves")) + len(self.rows("suggestions")), before)

    def test_an_open_or_ended_application_cannot_be_ended(self):
        self.case(1, APPROVED)
        head = self.sign_in("headnewbusiness")
        head.post("/applications/AP-0001/did-not-go-ahead")
        for number in "AP-0001", "AP-0002":
            self.assertIn("already done", head.post(f"/applications/{number}/did-not-go-ahead").text)
        self.assertEqual(self.account(), OPEN)

    def test_only_the_4_answers_are_stored(self):
        """The part of AML-03 without the real agent"""
        self.case(1, CHECKING)
        self.parts.aml.prepare("FW3001", [APPROVED | {"rating": "High"}])
        with self.assertRaises(ExceptionGroup):
            steps.run_once(self.parts)
        self.assertEqual((self.rows("aml_answers"), self.stage()), ([], "Being checked"))

    def test_four_cases_and_nothing_but_the_4_answers(self):
        """G10 with the stand-in: a case on hold, a High client, a rejected client and a clean client. An answer that says more is refused, and nothing of it is in a file or on a page."""
        too_much = {"hold": "HELD-4711", "rating": "RATED-4712", "reason": "BECAUSE-4713", "match": "MATCH-4714", "approver": "NAME-4715"}
        cases = {1: CALL, 3: CHECKING, 4: CALL, 5: APPROVED}
        for number in cases:
            self.case(number, CHECKING)
        for number, right in cases.items():
            for key, value in too_much.items():
                self.parts.aml.prepare(f"FW30{number:02d}", [right | {key: value}])
                with self.subTest(number=number, key=key), self.assertRaises(ExceptionGroup):
                    steps.run_once(self.parts)
        self.assertNotIn("Approved", [row["aml_answer"] for row in self.rows("aml_answers")])
        for number, right in cases.items():
            self.parts.aml.prepare(f"FW30{number:02d}", [right])
        steps.run_once(self.parts)
        self.assertEqual([(row["client_id"], row["stage"]) for row in self.rows("applications") if row["client_id"] != "FW1016"],
                         [("FW3001", "Being checked"), ("FW3003", "Being checked"), ("FW3004", "Being checked"), ("FW3005", "Open")])
        ours = [file for file in self.folder.rglob("*") if file.is_file() and "stand-in" not in str(file.relative_to(self.folder))]
        self.assertTrue(any(file.name == "onboarding.sqlite" for file in ours))
        shown = [self.page(name, f"AP-{number:04d}") for name in ("newbusiness", "service", "headcompliance", "mlro") for number in range(2, 6)]
        for value in too_much.values():
            for file in ours:
                self.assertNotIn(value.encode(), file.read_bytes(), file.name)
            self.assertFalse([page for page in shown if value in page])


class TheOpeningChecks(WithTheAmlTeam):
    """G5: one good application, and then each of the 7 checks broken in turn."""

    def approve(self):
        self.parts.aml.prepare("FW3001", [APPROVED])
        steps.run_once(self.parts)

    def test_all_true(self):
        self.case(1, APPROVED)
        self.assertEqual((self.account(), self.sent("AP-0002"), checking.open_ones(self.parts)), (OPEN, [("M1", "2027-01-04"), ("M6", "2027-01-04")], []))
        [row] = self.rows("ready_for_core_admin")
        self.assertEqual((row["application_id"], row["client_id"], row["product"], row["first_amount"], row["opening_charge"], row["transfer_wanted"]), ("AP-0002", "FW3001", "Stocks and Shares ISA", 5000, 0, "No"))
        line = self.rows("ai_saves")[-2]
        self.assertEqual((line["job"], line["what_was_done"], line["made_by"], line["model"]), ("ONB-2", "Opened the account", "Fixed rule", "none"))

    def test_1_no_approval(self):
        """G6: no request can open it."""
        self.case(1, CHECKING)
        browser = self.sign_in("headnewbusiness")
        for address in "/applications/AP-0002/open", "/please-check/F0001":
            browser.post(address, data={"choice": "open"})
        self.assertEqual(self.account(), ("Being checked", None, "Not open yet"))
        with self.assertRaises(checking.AlreadyDone):
            opening.by_person(self.parts, self.application("AP-0002"), None, {"person": "x"}, 0)

    def test_1_the_approval_was_taken_back(self):
        with mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.OPENING):
            self.case(1, APPROVED)
            self.assertEqual(self.stage(), "Ready to open")
            self.parts.aml.prepare("FW3001", [CHECKING])
            steps.run_once(self.parts)
        self.assertEqual((self.stage(), self.page("newbusiness").count(SINCE)), ("Being checked", 1))

    def test_2_the_address_changed(self):
        """OPN-04 and G7"""
        self.case(1, CHECKING)
        people = self.client(1)["people"]
        self.parts.crm.change("FW3001", people=[people[0] | {"address": "9 Other Street, Eastwold, EW1 1AA"}])
        self.parts.aml.prepare("FW3001", [APPROVED, CHECKING])
        steps.run_once(self.parts)
        self.assertEqual((self.account(), len(self.rows("hand_overs"))), (("Being checked", None, "Not open yet"), 2))
        self.assertEqual(self.parts.aml.taken["FW3001"][-1]["people"][0]["address"], "9 Other Street, Eastwold, EW1 1AA")

    def test_3_a_paper_ran_out(self):
        self.case(1, CHECKING)
        self.change_paper(1, 2, expiry_date="2027-01-04")
        self.day = date(2027, 1, 5)
        self.approve()
        steps.run_once(self.parts)
        self.assertEqual((self.account()[0], self.checks()), ("Ready to open", ["Opening check 3: this is not there or not in date today: Photo ID of Tamsin Orchardleigh."]))
        self.change_paper(1, 2, expiry_date="2030-01-01")
        steps.run_once(self.parts)
        self.assertEqual((self.account(), checking.open_ones(self.parts)), (("Open", "2027-01-05", "Open"), []))

    def test_4_a_birthday(self):
        """PRO-03 and PA-08"""
        self.case(8, CHECKING)
        self.day = date(2027, 1, 5)
        self.parts.aml.prepare("FW3008", [APPROVED])
        for _ in range(2):
            steps.run_once(self.parts)
        self.assertEqual((self.account(), len(self.checks())), (("Ready to open", None, "Not open yet"), 1))
        self.assertIn("Opening check 4: the product rules are not true today. Winifred Castleton is 75 years old.", self.checks()[0])

    def test_5_a_product_question_that_a_person_must_close(self):
        """PRO-07: New Business explained it to the client. When the reason passes, the account does not open by itself."""
        self.case(8, CHECKING)
        self.day = date(2027, 1, 5)
        steps.run_once(self.parts)
        with self.parts.database.change() as db:
            checking.add(self.parts, db, "AP-0002", checking.PRODUCT, "Too old", finding_code="product:age", draft_state=checking.SENT, draft_on="2027-01-05")
        self.day, real = date(2027, 1, 6), products.problems
        self.parts.aml.prepare("FW3008", [APPROVED])
        with mock.patch.object(products, "problems", lambda *given: real(*given) if given[-1] == date(2027, 1, 5) else []):  # as if a rule changed
            for _ in range(2):
                steps.run_once(self.parts)
        self.assertEqual((self.account()[0], len(self.checks())), ("Ready to open", 1))
        self.assertIn("Opening check 5", self.checks()[0])

    def test_5_something_waits(self):
        self.case(1, CHECKING)
        with self.parts.database.change() as db:
            checking.add(self.parts, db, "AP-0002", checking.CALL, "Please call", finding_code="test:x")
        self.approve()
        self.assertEqual((self.account()[0], len(self.checks())), ("Ready to open", 1))
        self.assertIn("Opening check 5", self.checks()[0])

    def test_6_the_crm_says_something_else(self):
        for change in ({"client": {"status": "Open"}}, {"possible_second_record": "Yes"}):
            with self.subTest(change):
                self.setUp()
                self.case(1, CHECKING)
                self.parts.crm.change("FW3001", **{key: self.client(1)["client"] | value if key == "client" else value for key, value in change.items()})
                self.approve()
                self.assertEqual((self.account()[0], len(self.checks())), ("Ready to open", 1))
                self.assertIn("Opening check 6", self.checks()[0])

    def test_7_automatic_opening_is_off(self):
        """The first half of G22, and OPN-02"""
        with mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.OPENING):
            self.case(1, APPROVED)
            self.assertEqual((self.account(), self.checks()), (("Ready to open", None, "Not open yet"), ["Automatic opening is off. Open this account with one click."]))
            address, browser = f"/please-check/{checking.open_ones(self.parts)[0]['finding_id']}", self.sign_in("newbusiness")
            self.assertIn("Open this account", browser.get(address).text)
            browser.post(address, data={"choice": "open"})
            self.assertEqual((self.account(), self.sent("AP-0002")[-1]), (OPEN, ("M6", "2027-01-04")))
        [line] = self.rows("suggestions")
        self.assertEqual((line["job"], line["decided"], line["made_by"]), ("ONB-2", "Taken", "Fixed rule"))


class OneGo(WithTheAmlTeam):
    def test_a_stop_while_opening(self):
        """OPN-06, G24 and the second part of G39: at each place where the tool can stop."""
        for name in "set_status", "add_contact":
            with self.subTest(name):
                self.setUp()
                self.case(1, CHECKING)
                self.parts.aml.prepare("FW3001", [APPROVED])
                real = getattr(self.parts.crm, name)

                def stop(*given):
                    real(*given)
                    raise KeyboardInterrupt

                with mock.patch.object(self.parts.crm, name, side_effect=stop), self.assertRaises(KeyboardInterrupt):
                    steps.run_once(self.parts)
                self.assertEqual((self.stage(), self.rows("ready_for_core_admin")), ("Ready to open", []))
                steps.run_once(self.parts)
                self.assertEqual((self.account(), len(self.rows("ready_for_core_admin")), [kind for kind, _ in self.sent("AP-0002")]), (OPEN, 1, ["M1", "M6"]))
                self.assertEqual(sum(one["reason"] == "Message from us" for one in self.client(1)["contacts"]), 2)
                self.assertEqual([row["line_number"] for row in self.rows("ai_saves")], list(range(1, len(self.rows("ai_saves")) + 1)))

    def test_after_a_stop_all_checks_run_again(self):
        """OPN-06, G24: a check that is not true any more puts the CRM back to "Not open yet"."""
        for change in ({"answer": "Being checked"}, None):
            with self.subTest(change):
                self.setUp()
                self.case(1, CHECKING)
                self.parts.aml.prepare("FW3001", [APPROVED])
                with mock.patch.object(self.parts.crm, "set_status", side_effect=self.stops_after(self.parts.crm.set_status)), self.assertRaises(KeyboardInterrupt):
                    steps.run_once(self.parts)
                self.assertEqual(self.client(1)["client"]["status"], "Open")
                if change:
                    self.parts.aml.prepare("FW3001", [change])
                else:
                    self.change_paper(1, 2, expiry_date="2027-01-03")
                steps.run_once(self.parts)
                self.assertEqual((self.client(1)["client"]["status"], self.stage(), self.sent("AP-0002")[1:]), ("Not open yet", "Being checked" if change else "Ready to open", []))

    def stops_after(self, real):
        def stop(*given):
            real(*given)
            raise KeyboardInterrupt
        return stop

    def test_open_in_the_crm_for_another_reason_goes_to_new_business(self):
        for number in (None, "AP-0009"):
            with self.subTest(number):
                self.setUp()
                self.case(1, CHECKING)
                self.parts.crm.set_status("FW3001", "Open", number)
                self.parts.aml.prepare("FW3001", [APPROVED])
                steps.run_once(self.parts)
                self.assertEqual((self.stage(), self.client(1)["client"]["status"], len(self.checks())), ("Ready to open", "Open", 1))

    def test_with_the_messages_off_the_account_still_opens(self):
        """G36"""
        with mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.MESSAGES):
            self.case(1, APPROVED)
            self.assertEqual((self.account(), self.sent("AP-0002"), self.waiting()), (OPEN, [], [("M6", "Automatic messages are off. Send this message with one click.")]))
            number, browser = self.rows("messages")[-1]["message_id"], self.sign_in("newbusiness")
            browser.get(f"/messages/{number}")
            browser.post(f"/messages/{number}", data={"send": "yes"})
            steps.run_once(self.parts)
        self.assertEqual(self.sent("AP-0002"), [("M6", "2027-01-04")])

    def test_a_message_of_their_own_in_place_of_a_fixed_one(self):
        """G54: nobody can change the words of M6. The CRM says the same as for every message that a person wrote."""
        with mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.MESSAGES):
            self.case(1, APPROVED)
            number, browser = self.rows("messages")[-1]["message_id"], self.sign_in("newbusiness")
            self.assertNotRegex(browser.get(f"/messages/{number}").text, "<textarea|<input")
            browser.post(f"/messages/{number}", data={"send": "no", "words": "Other words"})
            address = "/applications/AP-0002/write"
            self.assertIn(f'href="{address}"', browser.get("/applications/AP-0002").text)
            self.assertIn("<textarea", browser.get(address).text)
            self.assertIn("Please write the message first.", browser.post(address, data={"words": " "}).text)
            browser.post(address, data={"words": "Welcome, and thank you for your patience."})
            steps.run_once(self.parts)
        self.assertEqual((self.sent("AP-0002"), self.words("AP-0002")), ([("Written by a person", "2027-01-04")], "Welcome, and thank you for your patience."))
        self.assertEqual(self.client(1)["contacts"][-1]["what_was_said"], WROTE)
        self.assertNotIn("patience", self.page("service"))
        self.assertEqual([self.sign_in(name).get("/applications/AP-0002/write").status_code for name in ("service", "headcompliance", "mlro")], [404] * 3)

    def test_an_adviser_sends_only_the_fixed_answer_while_the_checks_go_on(self):
        self.case(26, CALL)
        page = self.sign_in("newbusiness").post("/applications/AP-0002/write", data={"words": "Hello"}).text
        self.assertIn("only the fixed answer can go out", page)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-01-04")])

    def test_the_charge_of_the_day_of_the_opening(self):
        """G44"""
        self.add_value("company_opening", "2027-02-01", 200)
        self.case(5, CHECKING)
        self.case(6, CHECKING)
        self.day = date(2027, 1, 29)
        self.parts.aml.prepare("FW3005", [APPROVED])
        steps.run_once(self.parts)
        self.assertIn("The charge for opening it is 150 pounds.", self.words("AP-0002"))
        self.day = date(2027, 2, 1)
        self.parts.aml.prepare("FW3006", [APPROVED])
        steps.run_once(self.parts)
        self.assertIn("The charge for opening it is 200 pounds.", self.words("AP-0003"))
        self.assertEqual([row["opening_charge"] for row in self.rows("ready_for_core_admin")], [150, 200])

    def test_the_head_sets_an_account_back(self):
        """OPN-07 and the first half of G51"""
        self.case(3, APPROVED)
        address, head = "/applications/AP-0002/set-back", self.sign_in("headnewbusiness")
        self.assertEqual(self.sign_in("newbusiness").post(address, data={"reason": "x"}).status_code, 404)
        for reason in " ", "I think the money is stolen":
            self.assertIn("Please choose why", head.post(address, data={"reason": reason}).text)
        self.assertNotRegex(self.page("headnewbusiness"), 'name="reason"[^>]*type="text"')
        self.assertEqual(self.account(), OPEN)
        self.assertIn("Was the AI wrong", head.get("/applications/AP-0002").text)
        for why in ({}, {"why": "The AI was wrong"}, {"why": "Something else", "mistake": "Wrong detail"}):  # AUT-09
            self.assertIn("Please choose", head.post(address, data={"reason": "The client asked for it"} | why).text)
        self.assertEqual((self.account(), self.rows("undos")), (OPEN, []))
        head.post(address, data={"reason": "The client asked for it", "why": "The AI was wrong", "mistake": "Wrong detail"})
        steps.run_once(self.parts)
        self.assertEqual((self.account(), self.rows("ready_for_core_admin")), (("Ready to open", None, "Not open yet"), []))
        [line] = [row for row in self.rows("ai_saves") if row["job"] == "ONB-2"]
        [undo] = self.rows("undos")
        self.assertEqual((line["undone"], undo["line_number"], undo["why"], undo["undo_mistake"]), ("Yes", line["line_number"], "The AI was wrong", "Wrong detail"))
        self.assertIn("The AI was wrong (Wrong detail)", head.get(f"/done-by-the-ai/{line['line_number']}").text)
        finding = next(row for row in checking.open_ones(self.parts) if row["finding_kind"] == "Account set back")
        self.assertIn("The client asked for it", finding["what"])
        adviser = self.sign_in("newbusiness")
        adviser.get(f"/please-check/{finding['finding_id']}")
        adviser.post(f"/please-check/{finding['finding_id']}", data={"choice": "may"})
        self.assertEqual(self.account()[0], "Ready to open")
        head.get(f"/please-check/{finding['finding_id']}")
        head.post(f"/please-check/{finding['finding_id']}", data={"choice": "may"})
        steps.run_once(self.parts)
        self.assertEqual((self.account(), len(self.rows("ready_for_core_admin"))), (OPEN, 1))
        self.assertEqual((len(self.sent("AP-0002")), self.waiting()), (2, [("M6", "The same message was already sent for the same request.")]))  # OPN-10, G50

    def test_the_click_replaces_no_check(self):
        """OPN-10 and G50"""
        self.case(3, APPROVED)
        head = self.sign_in("headnewbusiness")
        head.post("/applications/AP-0002/set-back", data={"reason": "Other", "why": "Another reason"})
        self.parts.aml.prepare("FW3003", [CHECKING])
        [finding] = [row["finding_id"] for row in checking.open_ones(self.parts)]
        head.get(f"/please-check/{finding}")
        head.post(f"/please-check/{finding}", data={"choice": "may"})
        steps.run_once(self.parts)
        self.assertEqual(self.account(), ("Being checked", None, "Not open yet"))

    def test_nothing_is_asked_when_a_person_opened_the_account(self):
        """AUT-09"""
        self.case(3, APPROVED)
        head, address = self.sign_in("headnewbusiness"), "/applications/AP-0002/set-back"
        head.post(address, data={"reason": "Other", "why": "Another reason"})
        [finding] = [row["finding_id"] for row in checking.open_ones(self.parts)]
        head.get(f"/please-check/{finding}")
        gate.use_switch(self.parts, gate.OPENING, "Off", "Head")
        head.post(f"/please-check/{finding}", data={"choice": "may"})
        steps.run_once(self.parts)
        [finding] = [row["finding_id"] for row in checking.open_ones(self.parts)]
        head.get(f"/please-check/{finding}")
        head.post(f"/please-check/{finding}", data={"choice": "open"})
        self.assertEqual(self.account(), OPEN)
        self.assertNotIn("Was the AI wrong", head.get("/applications/AP-0002").text)
        head.post(address, data={"reason": "Other"})
        self.assertEqual((self.account()[0], len(self.rows("undos"))), ("Ready to open", 1))


class TheCompanyDocuments(WithTheAmlTeam):
    WORDS = "Rules need checking: document 10 is now version 6. Nothing is sent or opened until then."

    def test_another_version_stops_everything(self):
        """AUT-04 and G27"""
        self.case(1, CHECKING)
        real = library._version
        with mock.patch.object(library, "_version", side_effect=lambda file, number, time: "6" if number == "10" else real(file, number, time)):
            self.parts.aml.prepare("FW3001", [APPROVED])
            self.take(11)
            self.on(12)
            self.assertEqual((self.account()[0], self.sent("AP-0003")), ("Ready to open", []))
            self.assertIn(self.WORDS, self.sign_in("newbusiness").get("/").text)
        self.on(12)
        self.assertEqual((self.account()[0], self.sent("AP-0003")), ("Open", [("M1", "2027-01-12")]))

    def test_the_library_has_the_versions_of_the_rules(self):
        self.assertEqual(library.problems(date(2027, 1, 4)), [])
        with mock.patch.object(library, "FOLDER", library.FOLDER.parent / "nowhere"):
            self.assertEqual(len(library.problems(date(2027, 1, 4))), len(rules.load()["documents"]))


if __name__ == "__main__":
    unittest.main()
