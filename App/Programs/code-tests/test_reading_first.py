"""Version 1.46 (section 11, "After round 3"): the Ask box shows how it read the question, and searches when the person presses "Search". Also the two different messages of section 7. The questions here are in no test set."""
import re
import unittest
from html import unescape
from unittest import mock

from helpers import AppTest, PretendModel, PretendNeighbour, boxes_of
from right_plans import NOT_LISTED, plan

from app import testruns
from app.asking import NOT_HELD
from app.texts import say

CALLS = "Which calls came in October?"
RIGHT = plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2026-10"))


class ReadingTest(AppTest):
    def ask(self, question, prepared, who="service", sentence=None, **more):
        self.parts.asker.model.send = self.model = PretendModel({question: prepared}, sentence=sentence)
        browser = self.sign_in(who)
        return browser, browser.post("/ask", data={"question": question} | more)

    def press(self, browser, page, **typed):
        address = f"{page.url.path}/search"
        self.assertIn(f'action="{address}"', page.text)
        return browser.post(address, data=boxes_of(page.text, address) | {name.replace("_", "|", 1): value for name, value in typed.items()})

    def text(self, page):
        return unescape(re.sub(r"<[^>]+>", " ", page.text))

    def with_things(self, prepared, *things):
        return prepared[0], prepared[1] | {"things": [{"words": words, "entry": entry} for words, entry in things]}


class SearchTest(ReadingTest):
    def test_the_reading_comes_first_and_no_record_is_shown_before_search(self):
        browser, page = self.ask(CALLS, RIGHT, sentence="Calls came in.")
        self.assertIn(say("check_the_reading"), self.text(page))
        self.assertIn("How I read your question", page.text)
        self.assertIn("Contacts. How is Phone. Date is October 2026.", self.text(page))
        self.assertNotIn("<table", page.text)
        self.assertNotRegex(page.text, r"H\d{3}")
        self.assertNotIn("Calls came in.", page.text)
        self.assertFalse(any("Answer the question in one to three" in text for text in self.model.sent))
        self.assertNotIn("<table", browser.get(page.url.path).text)  # opened again, it still waits
        self.assertEqual(browser.post(f"{page.url.path}/spreadsheet").status_code, 404)
        after = self.press(browser, page)
        self.assertRegex(after.text, r"H\d{3}")
        self.assertIn("Calls came in.", after.text)
        self.assertNotIn(say("check_the_reading"), self.text(after))
        self.assertNotIn(say("reading_corrected"), after.text)
        self.assertEqual(self.parts.database.rows("suggestions"), [])
        self.assertNotIn("/search", browser.get(page.url.path).text)

    def test_a_reading_that_is_changed_before_search_is_searched_by_code_alone(self):
        browser, page = self.ask(CALLS, RIGHT)
        self.model.sent.clear()
        after = self.press(browser, page, value_1="November 2026")
        self.assertIn("Date is November 2026", self.text(after))
        self.assertIn(say("reading_corrected"), after.text)
        self.assertRegex(after.text, r"H\d{3}")
        self.assertEqual(self.model.sent, [])
        self.assertEqual([(row["decided"], row["suggested"], row["changed_to"]) for row in self.parts.database.rows("suggestions")], [("Changed", "Date is 2026-10", "Date is 2026-11")])

    def test_a_value_that_does_not_fit_is_explained_and_nothing_is_searched(self):
        browser, page = self.ask(CALLS, RIGHT)
        after = self.press(browser, page, value_1="soon")
        self.assertIn("soon", self.text(after))
        self.assertNotIn("<table", after.text)
        self.assertIn(f'action="{page.url.path}/search"', after.text)

    def test_only_the_person_who_asked_can_press_search_and_twice_changes_nothing(self):
        browser, page = self.ask(CALLS, RIGHT)
        self.assertEqual(self.sign_in("teamleader").post(f"{page.url.path}/search", data={}).status_code, 404)
        first = self.press(browser, page)
        again = browser.post(f"{page.url.path}/search", data={"part": "Client"})
        self.assertEqual(again.url.path, first.url.path)
        self.assertIn("October 2026", self.text(again))

    def test_a_question_about_our_rules_waits_too_and_then_shows_the_document(self):
        question = "How long may a transfer take?"
        browser, page = self.ask(question, ("Company rules and procedures", {"client": ""}))
        self.assertIn("Company rules and procedures", self.text(page))
        self.assertIn(say("check_the_reading"), self.text(page))
        with mock.patch.object(self.parts.asker, "rule", return_value={"text": "Ten days.", "sources": [{"document": "Document 15", "section": "2"}]}) as asked:
            self.assertNotIn("Ten days.", browser.get(page.url.path).text)
            asked.assert_not_called()
            self.assertIn("Ten days.", self.press(browser, page).text)

    def test_without_the_model_the_rows_are_still_shown_after_search(self):
        browser, page = self.ask(CALLS, RIGHT)
        self.model.stopped = True
        after = self.press(browser, page)
        self.assertRegex(after.text, r"H\d{3}")

    def test_fixed_messages_come_at_once(self):
        for question, prepared, who, message in (
                ("Which clients have a boat?", self.with_things(plan("Client"), ("boat", NOT_HELD)), "service", "nothing_found"),
                ("What did Colin Strathdee call about?", plan("Contact", client="Colin Strathdee"), "payments", "nothing_found"),
                ("Where does the wealth of FW1006 come from?", plan("Client", client="FW1006", show=["Source of wealth (as told by the client)"]), "service", "nothing_found"),
                ("Which clients live in Spain?", plan("Client", ("Country", "is", "Spain")), "analyst", "no_client_access"),
                ("Which withdrawals are there?", plan("Withdrawal"), "dpo", "one_client"),
                ("Is Lucien Vautrin rated High?", None, "service", "aml_not_shown"),
                ("When did Grace call?", plan("Contact", client="Grace"), "service", "which_client")):
            with self.subTest(question):
                _, page = self.ask(question, prepared, who)
                self.assertIn(say(message), self.text(page))
                self.assertNotIn("/search", page.text)
                self.assertNotIn("How I read your question", page.text)
                self.assertNotIn("/correct", page.text)


class TwoMessagesTest(ReadingTest):
    QUESTION = "Which settlors live overseas?"
    THINGS = ("settlors", "Linked person: Role"), ("live overseas", "Linked person: Country")

    def message_of(self, page):
        text = self.text(page)
        return [name for name in ("nothing_found", "no_record_fits", "build_it_here", "not_understood") if say(name) in text]

    def test_words_that_are_covered_but_no_search_give_the_second_message_with_the_reading(self):
        """The AI chose both fields, and then left the country out of its search."""
        for show in ([NOT_LISTED], []):
            browser, page = self.ask(self.QUESTION, self.with_things(plan("Linked person", ("Role", "is", "Settlor"), show=show), *self.THINGS))
            self.assertEqual(self.message_of(page), ["build_it_here"], show)
            self.assertIn("How I read your question", page.text)
            self.assertIn("Linked people. Role is Settlor.", self.text(page))
            self.assertNotIn("<table", page.text)
            self.model.sent.clear()
            after = self.press(browser, page, field_new="Country", test_new="is not", value_new="United Kingdom")
            self.assertIn("Country is not United Kingdom", self.text(after))
            self.assertIn(say("reading_corrected"), after.text)
            self.assertEqual(self.model.sent, [])

    def test_a_word_that_nothing_covers_keeps_the_fixed_message_alone(self):
        _, page = self.ask("Which settlors play chess?", self.with_things(plan("Linked person", ("Role", "is", "Settlor"), show=[NOT_LISTED]), ("settlors", "Linked person: Role")))
        self.assertEqual(self.message_of(page), ["nothing_found"])
        self.assertNotIn("How I read your question", page.text)
        self.assertNotIn("/correct", page.text)

    def test_a_plan_that_never_fits_gives_the_second_message_with_the_parts_that_fit(self):
        question = "How many clients have a Stocks and Shares ISA?"
        browser, page = self.ask(question, plan("Client", ("Product", "is", "Gold"), ("Status", "is", "Open"), do="Count"))
        self.assertEqual(self.message_of(page), ["build_it_here"])
        self.assertNotIn("Gold", page.text)
        self.assertIn("Status is Open", self.text(page))
        self.assertTrue(self.model.sent)
        same = self.press(browser, page)  # nothing was built yet. "The number is 38" would look like the answer
        self.assertEqual(self.message_of(same), ["build_it_here"])
        self.assertNotIn("The number is", same.text)
        after = self.press(browser, page, field_0="Product", test_0="is", value_0="Stocks and Shares ISA")
        self.assertIn("Product is Stocks and Shares ISA", self.text(after))
        self.assertIn("The number is", self.text(after))

    def test_it_never_says_that_a_hidden_field_is_held(self):
        """The words are covered by a field that this person may not see. Then the fixed message stands alone."""
        for who, message in (("service", ["nothing_found"]), ("newbusiness", ["build_it_here"])):
            _, page = self.ask("Which clients told us their source of wealth?", self.with_things(plan("Client", show=[NOT_LISTED]), ("source of wealth", "Client: Source of wealth (as told by the client)")), who)
            self.assertEqual(self.message_of(page), message, who)
            self.assertEqual("/search" in page.text, who == "newbusiness", who)

    def test_a_search_that_finds_no_record_shows_how_it_was_read(self):
        browser, page = self.ask("Which calls came in January 2019?", plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2019-01")))
        after = self.press(browser, page)
        self.assertEqual(self.message_of(after), ["no_record_fits"])
        self.assertIn("Date is January 2019", self.text(after))
        self.assertIn(f'action="{page.url.path}/correct"', after.text)
        self.assertNotIn("<table", after.text)

    def test_a_kind_of_paper_that_is_not_open_to_the_person_is_never_said_to_be_missing(self):
        """The CRM holds such papers. "No record fits this search." would be false, and the words are the same for every client, so they give nothing away."""
        kind = "Source of wealth evidence"
        self.assertTrue([row for row in self.parts.database.rows("papers") if row["type"] == kind])
        for who, message in (("service", "nothing_found"), ("newbusiness", None)):
            for client in ("FW1001", "FW1006"):
                browser, page = self.ask(f"Which source of wealth evidence do we have of {client}?", plan("Paper", ("Type of paper", "is", kind), client=client), who)
                after = self.press(browser, page) if "/search" in page.text else page
                if message:
                    self.assertEqual(self.message_of(after), [message], client)
                else:
                    self.assertNotIn(say("nothing_found"), self.text(after), client)

    def test_an_order_for_several_clients_never_points_to_a_search_that_is_not_there(self):
        with mock.patch.object(self.parts.orders, "group", return_value=(self.QUESTION, "Call the client", "2027-01-05")), mock.patch.object(self.parts.orders, "for_several", return_value=True):
            self.parts.asker.model.send = PretendModel({self.QUESTION: self.with_things(plan("Linked person", ("Role", "is", "Settlor"), show=[NOT_LISTED]), *self.THINGS)})
            page = self.sign_in("service").post("/ask", data={"question": "Remind me tomorrow to call all settlors overseas"})
        self.assertEqual(self.message_of(page), ["not_understood"])


class RuleTest(ReadingTest):
    QUESTION = "Was Leonard Ashcombe charged correctly?"
    RULE = say("rule_not_looked_up")

    def test_a_changed_reading_says_that_the_rule_was_not_looked_up(self):
        browser, page = self.ask(self.QUESTION, plan("Charge", client="Leonard Ashcombe"))
        after = self.press(browser, page, field_new="Amount (pounds)", test_new="more than", value_new="1")
        self.assertRegex(after.text, r"C\d{3}")
        self.assertIn(self.RULE, self.text(after))
        self.assertIn(self.RULE, self.text(browser.get(after.url.path)))

    def test_it_is_not_said_when_no_rule_was_asked_for_or_the_reading_was_not_changed(self):
        browser, page = self.ask(CALLS, RIGHT)
        self.assertNotIn(self.RULE, self.text(self.press(browser, page, value_1="November 2026")))
        browser, page = self.ask(self.QUESTION, plan("Charge", client="Leonard Ashcombe"))
        with mock.patch.object(self.parts.asker, "rule", return_value={"text": "Free for some.", "sources": []}):
            self.model.rule = "When are paper statements free?"
            after = self.press(browser, page)
            self.assertIn("Free for some.", after.text)
            self.assertNotIn(self.RULE, self.text(after))


class MarkTest(ReadingTest):
    def mark(self, question, prepared, right):
        self.parts.asker.model.send = PretendModel({question: prepared})
        return self.parts.test_runs._mark({"No.": "T1", "Asked by": "service", "Question": question, "Right records": None, "Right number": None, "Right answer in words": say(right)})

    def test_each_message_is_right_only_for_its_own_kind_of_question(self):
        """Section 7, version 1.48."""
        nothing_fits = "Which calls came in January 2019?", plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2019-01"))
        not_held = "Which clients have a boat?", self.with_things(plan("Client"), ("boat", NOT_HELD))
        for asked, right, is_right, wrong_detail in ((nothing_fits, "no_record_fits", True, 0), (nothing_fits, "nothing_found", False, 1), (not_held, "nothing_found", True, 0), (not_held, "no_record_fits", False, 0)):
            mark = self.mark(*asked, right)
            self.assertEqual((mark["right"], testruns.scores({"marks": [mark]})["wrong_detail"]), (is_right, wrong_detail), (asked[0], right))
        self.assertIn("Date is January 2019", self.mark(*nothing_fits, "no_record_fits")["reading"])  # so that a person can see if the reading fits the question


if __name__ == "__main__":
    unittest.main()
