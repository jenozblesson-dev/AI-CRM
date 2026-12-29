"""Missing papers are asked for, and reminders go out by themselves."""
from datetime import date
from unittest import mock

from helpers import unittest
from pypdf import PdfReader
from test_papers import Papers, pdf

from app import checking, crm, gate, letters, messages, rules, steps, texts

ENDING = "This message was sent automatically. To speak to a person, write to newbusiness@fernhaven.example."


class Messages(Papers):
    with_messages = True

    def setUp(self):
        super().setUp()
        self.day = date(2027, 1, 4)
        self.parts.today = lambda: self.day

    def on(self, day, month=1):
        self.day = date(2027, month, day)
        steps.run_once(self.parts)

    def sent(self, number="AP-0001"):
        return [(row["kind"], row["sent_on"]) for row in self.rows("messages") if row["application_id"] == number and row["message_state"] == "Sent"]

    def words(self, number="AP-0001"):
        return [row for row in self.rows("messages") if row["application_id"] == number][-1]["words"]

    def waiting(self, number="AP-0002"):
        return [(row["kind"], row["waits_because"]) for row in self.rows("messages") if row["application_id"] == number and row["message_state"] == "Waits for a person"]

    def new_paper(self, client_id, place, data=None, **changes):
        """The client sends another paper in place of the one at this place."""
        record = self.parts.crm.client(client_id)
        paper_id = f"{client_id}-P{50 + len(record['papers'])}"
        (self.parts.crm.folder / client_id / f"{paper_id}.pdf").write_bytes(data or pdf(paper_id))
        self.parts.crm.change(client_id, papers=[*record["papers"], record["papers"][place - 1] | {"paper_id": paper_id, "file": f"{paper_id}.pdf", "added_on": self.parts.today().isoformat()} | changes])

    def bill(self, issued, name="Ravi Kesteven"):
        self.new_paper("FW3011", 3, issue_date=issued, read={"full_name": name, "issue_date": issued})
        steps.run_once(self.parts)


class TheFirstMessage(Messages):
    def test_rowan_ackerley_gets_one_message_with_five_things(self):
        """G2"""
        for _ in range(3):
            steps.run_once(self.parts)
        self.assertEqual((self.sent(), checking.open_ones(self.parts)), ([("M1", "2027-01-04")], []))
        self.assertEqual(self.words().count("\n- "), 5)
        for words in ("Dear Rowan Ackerley", "- The application form, filled in and signed", "- Photo ID of Rowan Ackerley: a passport", "no more than 3 months old", "- Total amount", "- Source of the money"):
            self.assertIn(words, self.words())
        self.assertEqual(self.rows("messages")[0]["sent_to"], "rowan.ackerley@mail.example")

    def test_both_papers_of_the_second_client_are_in_one_message(self):
        """MSG-01"""
        self.take(12)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-01-04")])
        self.assertEqual([line.split(":")[0] for line in self.words("AP-0002").splitlines() if line.startswith("- ")], ["- Photo ID of Maya Lindqvist-Barr", "- Proof of address of Maya Lindqvist-Barr"])

    def test_a_complete_application_gets_a_message_without_a_list(self):
        self.take(1)
        self.assertIn("You do not need to send anything else for now.", self.words("AP-0002"))

    def test_a_paper_that_is_not_right_is_named_with_its_reason(self):
        self.take(11)
        self.assertIn("We cannot use what we have now: This paper is more than 3 months old.", self.words("AP-0002"))

    def test_unclear_owners_are_decided_before_the_message(self):
        self.take(21)
        self.assertEqual((self.sent("AP-0002"), self.waiting()), ([], [("M1", "Something else in this application waits for a person.")]))
        self.decide(choice="right")
        self.assertEqual((self.sent("AP-0002"), self.waiting()), ([("M1", "2027-01-04")], []))

    def test_a_form_without_a_main_contact_sends_nothing(self):
        """The first two forms of G32."""
        self.take(4, crm={"client": self.client_of(4) | {"main_contact": None}})
        self.take(5, crm={"client": self.client_of(5) | {"main_contact": "Quentin Sedgemoor"}})
        self.assertEqual((self.sent("AP-0002"), self.sent("AP-0003")), ([], []))
        self.assertEqual([row["finding_kind"] for row in checking.open_ones(self.parts)], ["Main contact"] * 2)

    def client_of(self, number):
        import json
        from helpers import PRACTICE
        return json.loads(PRACTICE.read_text(encoding="utf-8"))[f"PA-{number:02d}"]["client"]


class Reminders(Messages):
    def test_two_reminders_on_the_right_days(self):
        """MSG-04 and the first half of G3."""
        for day in range(4, 32):
            self.on(day)
        self.assertEqual(self.sent(), [("M1", "2027-01-04"), ("M3", "2027-01-11"), ("M4", "2027-01-18")])
        self.assertIn("We close your application on 3 February 2027", self.words())

    def test_a_right_paper_starts_the_days_again(self):
        """MSG-06 and G4"""
        self.take(12)
        self.on(11)
        self.on(12)
        self.new_paper("FW3012", 2, person_id="FW3012-2", read={"full_name": "Maya Lindqvist-Barr"})
        for day in (12, 18, 19, 26):
            self.on(day)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-01-04"), ("M3", "2027-01-11"), ("M2", "2027-01-12"), ("M3", "2027-01-19"), ("M4", "2027-01-26")])
        second = next(row["words"] for row in self.rows("messages") if row["kind"] == "M2")
        self.assertIn("This came in and is what we need:\n\n- Photo ID of Maya Lindqvist-Barr\n\nWe still need this from you:\n\n- Proof of address of Maya Lindqvist-Barr", second)

    def test_one_message_in_a_day_takes_in_all_that_came(self):
        """MSG-07"""
        self.take(12)
        for person in ("FW3012-1", "FW3012-2"):
            self.new_paper("FW3012", 2, person_id=person, read={})
            steps.run_once(self.parts)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-01-04")])
        self.on(5)
        self.on(5)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-01-04"), ("M2", "2027-01-05")])

    def test_the_welcome_message_does_not_count_for_the_day(self):
        """C11"""
        one = lambda kind: {"kind": kind, "sent_on": "2027-01-04", "sent_by": "Onboarding tool"}  # noqa: E731
        self.assertEqual([messages._full_day(self.parts, [one(kind)]) for kind in ("M1", "M6")], [True, False])

    def test_when_the_list_is_complete_no_reminder_goes_out(self):
        self.take(11)
        self.on(5)
        self.bill("2026-12-20")
        for day in (12, 19, 29):
            self.on(day)
        self.assertEqual((self.sent("AP-0002"), self.stage()), ([("M1", "2027-01-04")], "New"))

    def test_another_number_of_days_counts_from_its_own_day(self):
        self.add_value("first_reminder", "2027-01-05", 2)
        self.take(11)
        self.on(5)
        self.bill("2026-09-01")
        for day in range(5, 12):
            self.on(day)
        self.assertEqual((self.sent(), self.sent("AP-0002")), ([("M1", "2027-01-04"), ("M3", "2027-01-11")], [("M1", "2027-01-04"), ("M2", "2027-01-05"), ("M3", "2027-01-07")]))

    def test_the_crm_was_away_when_a_reminder_was_due(self):
        """RUN-05"""
        steps.run_once(self.parts)
        away = mock.patch.object(self.parts.crm, "client", side_effect=crm.NotReached)
        newbusiness = self.sign_in("newbusiness")
        with away:
            with self.assertRaises(Exception):
                self.on(11)
            self.assertIn("The CRM cannot be reached. Nothing is sent or opened until it is back.", newbusiness.get("/applications").text)
        self.assertEqual(self.sent(), [("M1", "2027-01-04")])
        self.on(12)
        self.on(12)
        self.assertEqual(self.sent(), [("M1", "2027-01-04"), ("M3", "2027-01-12")])


class TheThirdWrongPaper(Messages):
    def test_a_person_calls_and_the_tool_writes_no_more(self):
        """G21. The first bill came with the application."""
        self.take(11)
        self.on(5)
        self.bill("2026-09-02")
        self.assertEqual(checking.open_ones(self.parts), [])
        self.on(6)
        self.bill("2026-12-20", name="Tobias Merrow")
        self.on(7)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-01-04"), ("M2", "2027-01-05")])
        self.assertEqual(self.open_findings(), [("Call the client", "Proof of address of Ravi Kesteven was not right 3 times. The tool writes no more messages about it. Please call the client.")])
        self.decide(choice="called")
        self.assertEqual((self.stage(), self.waiting()), ("Waiting for the client", []))
        for day in (8, 13, 14):
            self.on(day)
        self.assertEqual(self.sent("AP-0002")[2:], [("M3", "2027-01-14")])


class SendChecks(Messages):
    """G8: each check is broken in turn. The message waits with the right reason, and goes when the reason is gone."""

    def waits(self, reason, **record):
        self.take(11, crm=record)
        self.assertEqual((self.sent("AP-0002"), self.waiting()), ([], [("M1", reason)]))

    def test_1_only_the_words_of_the_six_messages(self):
        self.take(11)
        application, rows, sent = messages._facts(self.parts, "AP-0002")
        record = self.client(11)
        for message in (messages.Message("Written by a person", "Hello", to="x"), messages.write(self.parts, application, record, "M3", rows).__class__("M3", "Other words", to="x")):
            with self.subTest(message.kind), mock.patch.object(messages, "write", side_effect=lambda *_: messages.Message("M3", "The words", to="x")):
                self.assertIn("This is not one of the 6 fixed messages.", list(messages.problems(self.parts, application, record, message, rows, sent)))

    def test_2_nothing_else_waits(self):
        self.take(21)
        self.assertEqual((self.sent("AP-0002"), self.waiting()), ([], [("M1", "Something else in this application waits for a person.")]))

    def practice_client(self):
        self.take(11)
        self.parts.database.file.unlink()
        self.start()
        self.parts.today = lambda: self.day
        return self.client(11)["client"]

    def test_3_an_address_of_the_main_contact(self):
        client = self.practice_client()
        self.waits("The CRM has no confirmed email or home address of the main contact.", client=client | {"email": None}, people=[self.client(11)["people"][0] | {"address": None}])

    def test_3_another_address_for_letters(self):
        self.take_with_letters_to("7 Harbour Row, Eastwold", self.practice_client() | {"email": None})
        self.assertEqual(self.waiting(), [("M1", "The form names another address for letters: 7 Harbour Row, Eastwold.")])

    def take_with_letters_to(self, address, client):
        with mock.patch.object(steps.messages, "step"):
            self.take(11, crm={"client": client})
        with self.parts.database.change() as db:
            db.execute("UPDATE form_details SET letters_to = ?", [address])
        steps.run_once(self.parts)

    def test_4_only_papers_of_the_list(self):
        with mock.patch.object(steps.messages, "step"):
            self.take(11)
        with self.parts.database.change() as db:
            db.execute("UPDATE needed_papers SET type = 'Payslip' WHERE type = 'Proof of address'")
        messages.step(self.parts, "AP-0002", self.client(11))
        self.assertEqual(self.waiting(), [("M1", "The list holds something that the tool did not ask for by its own rules: Payslip.")])

    def test_5_a_support_need_a_pause_a_permission_and_a_complaint(self):
        """Also the second client of G18. New Business may not see what the CRM shows, so the reason is always the same."""
        reason = "The CRM shows something that this message would ignore. Ask a team leader in Customer Services before you send it."
        for record in ({"support_notes": [{"support": "No letters until 1 March 2027, agreed with the client"}]}, {"permissions": [{"kind": "Power of attorney", "checked_on": None}]}, {"open_complaint": "Yes"}):
            with self.subTest(record):
                self.setUp()
                self.waits(reason, **record)
                self.parts.crm.change("FW3011", support_notes=[], permissions=[], open_complaint="No")
                self.on(5)
                self.assertEqual((self.sent("AP-0002"), self.waiting()), ([("M1", "2027-01-05")], []))

    def test_6_not_twice_for_the_same_request(self):
        self.take(11)
        application, rows, sent = messages._facts(self.parts, "AP-0002")
        for kind in ("M1", "M2"):
            message = messages.write(self.parts, application, self.client(11), kind, rows)
            self.assertEqual(list(messages.problems(self.parts, application, self.client(11), message, rows, sent)), ["The same message was already sent for the same request."])

    def test_the_switch_is_off(self):
        """The part of G36 about messages, and G37."""
        with mock.patch.object(gate, "may_work_alone", return_value=False):
            self.take(3)
            self.assertEqual(self.sent("AP-0001"), [])
            self.assertEqual(self.waiting("AP-0001"), [("M1", "Automatic messages are off. Send this message with one click.")])

    def test_large_print_goes_out_as_a_letter_in_large_print(self):
        """The first client of G18."""
        self.take(11, crm={"support_notes": [{"support": "Letters in large print"}]})
        [row] = [row for row in self.rows("messages") if row["application_id"] == "AP-0002"]
        self.assertEqual((row["message_state"], row["sent_how"], row["sent_to"]), ("Sent", "Letter in large print", self.client(11)["people"][0]["address"]))
        page = PdfReader(messages.file_of(self.parts, row["message_id"])).pages[0]
        sizes = set()
        page.extract_text(visitor_text=lambda text, cm, tm, font, size: text.strip() and sizes.add(size))
        self.assertEqual(sizes, {letters.LARGE})
        self.assertIn("Dear Ravi Kesteven", page.extract_text())

    def test_a_client_without_an_email_gets_a_letter(self):
        client = self.practice_client()
        self.take(11, crm={"client": client | {"email": None}})
        self.assertEqual([row["sent_how"] for row in self.rows("messages")], ["Email", "Letter"])

    def test_a_client_who_prefers_letters_gets_one(self):
        """C13"""
        self.take(11, crm={"client": self.practice_client() | {"prefers": "Letter"}})
        [row] = [row for row in self.rows("messages") if row["application_id"] == "AP-0002"]
        self.assertEqual((row["sent_how"], row["sent_to"]), ("Letter", self.client(11)["people"][0]["address"]))


class APersonSends(Messages):
    def prepared(self):
        self.take(11, crm={"open_complaint": "Yes"})
        [row] = [row for row in self.rows("messages") if row["message_state"] == "Waits for a person"]
        browser = self.sign_in("newbusiness")
        return row, browser

    def test_as_it_is_or_not_at_all(self):
        for send, decided, went_out, later in ("yes", "Taken", [("M1", "2027-01-04")], ["M1", "M3"]), ("no", "Not used", [], ["M1"]):
            with self.subTest(decided):
                self.setUp()
                row, browser = self.prepared()
                address = f"/messages/{row['message_id']}"
                page = browser.get(address).text
                self.assertIn("The CRM shows something that this message would ignore. Ask a team leader in Customer Services before you send it.", page)
                self.assertNotIn("complaint", page)
                browser.post(address, data={"send": ""})
                self.assertEqual(len(self.waiting()), 1)
                browser.post(address, data={"send": send})
                self.assertEqual((self.sent("AP-0002"), self.waiting()), (went_out, []))
                [line] = self.rows("suggestions")
                self.assertEqual((line["job"], line["decided"], line["made_by"], line["value_group"], line["suggested"]), ("ONB-1", decided, "Fixed rule", "O", "M1. We have your application"))
                self.assertIn("This was already done.", browser.post(address, data={"send": send}).text)
                self.assertEqual(browser.get(address).status_code, 200)
                self.on(5)
                self.on(11)
                self.assertEqual([one["kind"] for one in self.rows("messages") if one["application_id"] == "AP-0002"], later)

    def test_messages_go_on_in_a_tax_year_without_an_isa_limit(self):
        """Found with the test copy: from 6 April 2027 no message of any product went out."""
        self.day = date(2027, 4, 6)
        self.take(12)
        self.assertEqual(self.sent("AP-0002"), [("M1", "2027-04-06")])

    def test_only_new_business_sees_the_page(self):
        row, browser = self.prepared()
        self.assertEqual([self.sign_in(name).get(address).status_code for name in ("service", "mlro", "headcompliance") for address in ("/messages", f"/messages/{row['message_id']}")], [404] * 6)
        self.assertIn("1 message waits for a click", self.tasks("newbusiness"))
        self.assertEqual(self.sign_in("service").post(f"/messages/{row['message_id']}", data={"send": "yes"}).status_code, 404)

    def test_the_messages_stand_on_the_page_of_the_application(self):
        self.take(11)
        words = "M1. We have your application"
        self.assertEqual([words in self.sign_in(name).get("/applications/AP-0002").text for name in ("newbusiness", "dpo", "service", "headcompliance")], [True, True, False, False])


class TheRecord(Messages):
    def test_each_message_is_an_entry_in_the_crm(self):
        """MSG-14"""
        steps.run_once(self.parts)
        [entry] = self.parts.crm.client("FW1016")["contacts"]
        self.assertEqual((entry["reason"], entry["direction"], entry["how"], entry["date"], entry["what_was_said"]), ("Message from us", "To client", "Email", "2027-01-04", "We wrote about the application. Ask New Business."))

    def test_a_stop_in_the_middle_leaves_one_message_and_one_line(self):
        """The part of G39 about messages. The tool stops right after the entry in the CRM was written."""
        real = self.parts.crm.add_contact

        def stop(*given):
            real(*given)
            raise KeyboardInterrupt

        with mock.patch.object(self.parts.crm, "add_contact", side_effect=stop), self.assertRaises(KeyboardInterrupt):
            steps.run_once(self.parts)
        self.assertEqual((self.rows("messages"), self.rows("ai_saves")), ([], []))
        steps.run_once(self.parts)
        self.assertEqual((len(self.rows("messages")), len(self.parts.crm.client("FW1016")["contacts"])), (1, 1))
        [line] = self.rows("ai_saves")
        self.assertEqual((line["line_number"], line["job"], line["made_by"], line["model"], line["rules_version"]), (1, "ONB-1", "Fixed rule", "none", rules.version()))
        self.assertNotIn("Rowan", str(line))

    def test_each_of_the_six_ends_in_the_same_way(self):
        """MSG-13"""
        self.take(5)
        application, rows, _ = messages._facts(self.parts, "AP-0002")
        for kind in messages.KINDS:
            words = messages.write(self.parts, application, self.client(5), kind, rows).words
            self.assertTrue(words.endswith(ENDING), kind)
            self.assertNotIn("{", words)

    def test_the_charge_is_the_one_of_the_day_of_the_opening(self):
        """The part of G44 about the words of M6."""
        self.add_value("company_opening", "2027-02-01", 200)
        self.take(5)
        application, rows, _ = messages._facts(self.parts, "AP-0002")
        for day, charge in ((date(2027, 1, 29), "150 pounds"), (date(2027, 2, 1), "200 pounds")):
            self.day = day
            self.assertIn(f"The charge for opening it is {charge}.", messages.write(self.parts, application, self.client(5), "M6", rows).words)

    def test_only_the_gaps_differ_from_the_texts(self):
        """MSG-03"""
        for number in (4, 9, 11, 13, 14, 15):
            self.take(number)
        self.on(11)
        for row in self.rows("messages"):
            name = {"M1": "M1_complete" if "anything else" in row["words"] else "M1"}.get(row["kind"], row["kind"])
            self.assertTrue(fits(texts.load()[name]["words"][0]["text"], row["words"]), row["words"])


def fits(text, words):
    """True when the fixed parts of the text stand in the words, one after the other."""
    place = 0
    for part in texts.GAP.split(text)[::2]:
        found = words.find(part, place)
        if found < 0:
            return False
        place = found + len(part)
    return True


if __name__ == "__main__":
    unittest.main()
