"""What a person may write to a client while the AML team has the case, or while a question is open that a worry can stand behind."""
import re
from datetime import date
from unittest import mock

from helpers import unittest
from test_opening import APPROVED, CALL, CHECKING
from test_passes import Passes
from test_replies import QUESTION, Replies
from test_reserved import REASON

from app import answers, checking, gate, messages, reserve, steps, writing

ONLY = "At this step, only the fixed answer can go out. If the client needs more, ask the Head of New Business."
FIXED = "We are checking your application. We will contact you as soon as we can."
FIRST_PHONE = "Phone the AML team on extension 4310 before you write."


class Writing(Passes):
    def write(self, name, number, words):
        return self.sign_in(name).post(f"/applications/{number}/write", data={"words": words}).text

    def box(self, name, number):
        return self.sign_in(name).get(f"/applications/{number}/write").text

    def fixed_words(self, page):
        """What the only button would send."""
        return re.search(r'<input type="hidden" name="words" value="([^"]*)">', page)[1].replace("&#x27;", "'")

    def own(self, number):
        return [row["words"] for row in self.rows("messages") if row["application_id"] == number and row["kind"] == messages.OWN]

    def refused(self, number):
        return [one["who"] for one in self.entries(number) if one["step"] == reserve.NOT_WRITTEN]


class FourApplications(Writing):
    """G65"""

    def setUp(self):
        super().setUp()
        off = mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.OPENING)
        off.start()
        self.addCleanup(off.stop)
        self.with_team, self.approved, self.passed = self.case(1, CHECKING), self.case(9, APPROVED), self.case(23, APPROVED)
        for number in self.approved, self.passed:
            self.add(number, checking.PAPER)
        finding = next(row for row in checking.open_ones(self.parts) if row["application_id"] == self.passed and row["finding_kind"] == checking.PAPER)
        self.answer(finding, choice="aml")
        self.contact = self.case(3, APPROVED)
        self.add(self.contact, checking.CONTACT)
        self.three = self.with_team, self.approved, self.passed

    def add(self, number, kind):
        with self.parts.database.change() as db:
            checking.add(self.parts, db, number, kind, "Please look at this")

    def same(self, page, number):
        client = self.parts.crm.client(self.application(number)["client_id"])["client"]["client_name"]
        return page.replace(number, "").replace(client, "")

    def test_an_adviser_sends_only_the_fixed_answer(self):
        pages = [self.same(self.box("newbusiness", number), number) for number in self.three]
        self.assertEqual(len(set(pages)), 1)
        self.assertIn(ONLY, pages[0])
        self.assertIn(FIXED, pages[0])
        self.assertNotIn("<textarea", pages[0])
        for number in self.three:
            ordinary = [one["step"] for one in self.ordinary(number)]
            page = self.write("newbusiness", number, "Hello, what is happening?")
            self.assertIn(ONLY, page)
            self.assertEqual(self.own(number), [])
            self.assertEqual([one["step"] for one in self.ordinary(number)], ordinary)
            self.assertEqual(self.refused(number), [self.name_of("newbusiness")])
            self.write("newbusiness", number, self.fixed_words(page).replace("\n", "\r\n"))
            self.assertEqual(len(self.own(number)), 1)
            self.assertIn(FIXED, self.own(number)[0])
        self.write("newbusiness", self.contact, "Who is the main contact?")
        self.assertEqual((self.own(self.contact), self.refused(self.contact)), (["Who is the main contact?"], []))

    def test_the_head_can_write_and_reads_to_phone_first(self):
        """The same for all three, whether a question is open or not."""
        for number in self.three:
            page = self.box("headnewbusiness", number)
            self.assertIn("<textarea", page)
            self.assertNotIn(ONLY, page)
            self.assertIn(FIRST_PHONE, page)
            self.write("headnewbusiness", number, "Please call me.")
            self.assertEqual((self.own(number), self.refused(number)), (["Please call me."], []))

    def test_a_call_that_the_aml_team_asks_for_changes_nothing(self):
        before = [self.box(name, self.with_team) for name in ("newbusiness", "headnewbusiness")]
        self.parts.aml.prepare("FW3001", [CALL])
        steps.run_once(self.parts)
        self.assertEqual([self.box(name, self.with_team) for name in ("newbusiness", "headnewbusiness")], before)
        self.write("newbusiness", self.with_team, writing.fixed_answer(self.parts, self.client(1)))
        self.assertEqual(len(self.own(self.with_team)), 1)

    def test_before_the_first_pass(self):
        number = self.with_unusual_paper(12, CHECKING)
        self.assertIn(ONLY, self.write("newbusiness", number, "Hello"))
        self.assertEqual(self.own(number), [])
        self.answer(self.question(number), choice="fine", reason=REASON)
        self.write("newbusiness", number, "Hello")
        self.assertEqual(self.own(number), ["Hello"])


class TheOtherPlaces(Writing):
    """A person can also write from a question, from a prepared message and from the page of an application where nothing happened."""

    with_replies = True
    email = Replies.email

    def question_from(self, client, draft=None):
        """The client asks something by email on the next day."""
        self.email(client, 5, "How long does it take?", QUESTION)
        finding = next(row for row in checking.open_ones(self.parts) if row["finding_kind"] == checking.QUESTION)
        with self.parts.database.change() as db:
            db.execute("UPDATE findings SET draft = ?, draft_from = ? WHERE finding_id = ?", [draft, "Document 02", finding["finding_id"]])
        return finding

    def test_the_answer_to_a_question(self):
        number = self.case(1, CHECKING)
        finding = self.question_from(1)
        page = self.sign_in("newbusiness").get(f"/please-check/{finding['finding_id']}").text
        self.assertIn(ONLY, page)
        self.assertNotIn("<textarea", page)
        self.assertIn(ONLY, self.answer(finding, send="yes", words="We have a problem").text)
        self.assertEqual((self.own(number), self.refused(number)), ([], [self.name_of("newbusiness")]))
        self.answer(finding, send="yes", words=self.fixed_words(page))
        self.assertIn(FIXED, self.own(number)[0])
        self.assertEqual([row["decided"] for row in self.rows("suggestions")], ["Taken"])

    def test_the_answer_to_a_question_beside_an_unusual_paper(self):
        """The model prepared something else, but only the fixed answer can go out now."""
        number = self.with_unusual_paper(12, CHECKING)
        finding = self.question_from(12, "Prepared by the model")
        page = self.sign_in("newbusiness").get(f"/please-check/{finding['finding_id']}").text
        self.assertNotIn("Prepared by the model", page)
        self.assertIn(FIXED, self.fixed_words(page))
        self.assertIn(FIRST_PHONE, self.sign_in("headnewbusiness").get(f"/please-check/{finding['finding_id']}").text)
        self.answer(finding, name="headnewbusiness", send="yes", words="We need the bill again.")
        self.assertEqual(self.own(number), ["We need the bill again."])

    def test_an_explanation(self):
        self.unusual.add("FW3016-P02")
        number = self.take(16)
        self.assertIn(checking.PAPER, [row["finding_kind"] for row in checking.open_ones(self.parts)])
        finding = next(row for row in checking.open_ones(self.parts) if row["finding_kind"] == checking.PRODUCT)
        page = self.sign_in("newbusiness").get(f"/please-check/{finding['finding_id']}").text
        self.assertIn(ONLY, page)
        self.assertNotIn(">Send this message<", page)
        words = answers.prepared(self.parts, self.application(number), finding).words
        self.assertIn(ONLY, self.answer(finding, send="yes", words=words).text)
        self.assertEqual(self.own(number), [])
        self.answer(finding, name="headnewbusiness", send="yes", words=words)
        self.assertEqual(self.own(number), [words])

    def test_a_prepared_message(self):
        """M1 waited for a click when the case went to the AML team."""
        with mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.MESSAGES):
            number = self.case(1, CHECKING)
        waiting = messages.waiting_of(self.parts, number)
        address = f"/messages/{waiting['message_id']}"
        browser = self.sign_in("newbusiness")
        page = browser.get(address).text
        self.assertIn(ONLY, page)
        self.assertNotIn(">Send this message<", page)
        self.assertIn(ONLY, browser.post(address, data={"send": "yes"}).text)
        self.assertEqual((self.sent(number), self.refused(number)), ([], [self.name_of("newbusiness")]))
        head = self.sign_in("headnewbusiness")
        self.assertIn(">Send this message<", head.get(address).text)
        head.post(address, data={"send": "yes"})
        self.assertEqual(self.sent(number), [("M1", "2027-01-04")])

    def test_when_nothing_happened(self):
        number = self.with_unusual_paper(12, CHECKING)
        self.day = date(2027, 2, 3)
        steps.run_once(self.parts)
        address, browser = f"/look-again/{number}", self.sign_in("newbusiness")
        page = browser.get(address).text
        self.assertIn(ONLY, page)
        self.assertIn(ONLY, browser.post(address, data={"send": "yes", "words": "Hello"}).text)
        self.assertEqual(self.own(number), [])
        browser.post(address, data={"send": "yes", "words": self.fixed_words(page)})
        self.assertEqual(len(self.own(number)), 1)


if __name__ == "__main__":
    unittest.main()
