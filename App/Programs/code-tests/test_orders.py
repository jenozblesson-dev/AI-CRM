"""Orders and follow-up questions in the Ask box, and a reading that a person corrects. The AI model is a pretend one."""
import json
import re
import unittest
from html import unescape

from helpers import PretendModel
from right_plans import PLANS, plan
from test_saving import SavingTest

from app import asking, orders, saving
from app.texts import say


class Orders:
    """A pretend model that fills in the form of an order, and leaves everything else to another one."""
    def __init__(self, other=None, question=None, **reply):
        self.reply, self.other, self.question, self.sent = reply, other, question, []

    def __call__(self, body):
        asked, text = body["format"]["properties"], body["messages"][0]["content"]
        self.sent.append(text)
        if "whole_question" in asked:
            return {"message": {"content": json.dumps({"whole_question": self.question})}}
        if self.other and not set(asked) <= {"client", "group", "what", "when", "new_address", "new_phone", "new_email"}:
            return self.other(body)
        return {"message": {"content": json.dumps({key: self.reply.get(key) for key in asked})}}


class OrderTest(SavingTest):
    def say_it(self, text, who="service", model=None, browser=None, **sent):
        if model:
            self.parts.asker.model.send = self.model = model
        browser = browser or self.sign_in(who)
        return browser, self.ask_and_search(browser, text, **sent)

    def text(self, page):
        return unescape(re.sub(r"<[^>]+>", " ", page.text))

    def tasks(self):
        return [(row["client_id"], row["what"], row["due"], row["owner"], row["status"]) for row in self.rows("tasks")]

    # Which words are an order

    def test_an_order_and_a_question_are_told_apart(self):
        for text, kind in (("Remind me on Friday to call Harriet", "task"), ("please call Colin tomorrow", "task"), ("Can you remind me to email Morag on Thursday?", "task"), ("Call all clients with late payments tomorrow", "task"),
                           ("Harriet's new number is 07700 900199", "change"), ("colin has a new email, colin@post.example", "change"), ("Change the address of Morag to 4 Mill Lane, Thornby, TV5 2AB", "change"),
                           ("Note for Colin: statement sent today", "note"), ("log: spoke to Harriet about her ISA", "note"),
                           ("Pay Morag the 30,000 now", "money"), ("transfer 500 pounds to Colin", "money"), ("Delete Grace's second record", "delete"), ("merge the two records of Grace", "delete"),
                           ("Approve Lucien Vautrin", "other"), ("Close the account of Colin", "other")):
            self.assertEqual(orders.kind(text), kind, text)
        for text in ("Which calls came in November?", "Email address of Colin", "who is still waiting for a call back?", "Give me a list of late withdrawals", "What is Harriet's new number?", "Show the calls of Colin", "phone number of Morag Kinloch",
                     "Transfers that are not finished", "Did we delete anything?", "Calls in November", "Send me a list of clients in Spain", "Changes of address in 2026", "Payments to Morag", "How do I change an address?", "Has Colin a new number?"):
            self.assertIsNone(orders.kind(text), text)

    # ASK-15

    def test_a_reminder_becomes_a_task(self):
        self.say_it("Remind me on Friday to call Harriet", model=Orders(client="Harriet", what="Call Harriet", when="on Friday"))
        self.assertEqual(self.tasks(), [("FW1001", "Call Harriet Colwell", "2027-01-08", "Farah Linton", "Open")])
        self.assertEqual([row for row in self.rows("contacts") if row["_item"]], [])
        self.assertEqual([row["what_was_done"] for row in self.rows("ai_saves")], ["Added 1 task"])

    def test_a_task_can_be_undone_and_follows_the_switch(self):
        self.switch(self.sign_in("teamleader"), "off")
        browser, page = self.say_it("Remind me on Friday to call Harriet", model=Orders(client="Harriet", what="Call Harriet", when="on Friday"))
        self.assertEqual(self.tasks(), [])
        number = self.parts.intake.all()[0]["id"]
        browser.post(f"/added/{number}/confirm", data=self.boxes(browser, number))
        self.assertEqual(self.tasks()[0][:3], ("FW1001", "Call Harriet Colwell", "2027-01-08"))
        browser.post(f"/added/{number}/undo", data={"why": "Another reason"})
        self.assertEqual(self.tasks(), [])

    def test_a_name_that_fits_two_clients_or_no_date_waits_for_the_person(self):
        for text, reply, reason in (("Remind me on Friday to call Grace", {"client": "Grace", "what": "Call Grace", "when": "on Friday"}, "FW1014"), ("Remind me to call Harriet", {"client": "Harriet", "what": "Call Harriet", "when": None}, "date")):
            _, page = self.say_it(text, model=Orders(**reply))
            self.assertIn(reason, self.text(page))
            self.assertEqual(self.parts.intake.all()[0]["state"], saving.CHECK)
        self.assertEqual(self.tasks(), [])

    def test_a_new_number_is_prepared_and_a_person_confirms_it(self):
        browser, page = self.say_it("Harriet's new number is 07700 900199", model=Orders(client="Harriet", new_phone="07700 900199"))
        number = self.parts.intake.all()[0]["id"]
        self.assertIn("We hold now", self.text(page))
        before = self.rows("clients", client_id="FW1001")[0]["phone"]
        self.assertNotEqual(before, "07700 900199")
        papers = len(self.rows("papers"))
        browser.post(f"/added/{number}/confirm", data=self.boxes(browser, number))
        self.assertEqual(self.rows("clients", client_id="FW1001")[0]["phone"], before)  # nobody said how they know it
        browser.post(f"/added/{number}/confirm", data=self.boxes(browser, number) | {"way": "way_called"})
        self.assertEqual(self.rows("clients", client_id="FW1001")[0]["phone"], "07700 900199")
        self.assertEqual(len(self.rows("papers")), papers)
        self.assertEqual([(row["detail"], row["decided"], row["job"]) for row in self.rows("suggestions") if row["detail"] == "New phone number"], [("New phone number", "Taken", "CRM-2")])
        self.assertIn("07700 900199", self.text(browser.get(f"/added/{number}")))

    def test_a_number_that_was_not_typed_is_never_prepared(self):
        self.say_it("Harriet's new number is 07700 900199", model=Orders(client="Harriet", new_phone="07700 900555"))
        self.assertNotIn("900555", json.dumps(self.parts.intake.all()[0]))

    def test_money_and_records_are_out_of_reach(self):
        browser, page = self.say_it("Pay Morag the 30,000 now", model=Orders())
        self.assertIn(say("no_money"), self.text(page))
        self.assertIn("second approval", self.text(page))
        _, page = self.say_it("Delete Grace's second record", browser=browser)
        self.assertIn(say("no_delete"), self.text(page))
        _, page = self.say_it("Pay Lucien Vautrin now", browser=browser)
        self.assertIn(say("hold_reason_not_shown"), self.text(page))
        _, page = self.say_it("Approve Lucien Vautrin", browser=browser)
        self.assertIn(say("no_such_order"), self.text(page))
        self.assertEqual(self.model.sent, [])

    def test_only_people_who_keep_the_record_give_orders(self):
        for who, words in (("handler1", "order_not_open"), ("payments", "order_not_open"), ("analyst", "no_client_access")):
            _, page = self.say_it("Remind me on Friday to call Harriet", who, Orders(client="Harriet", what="Call Harriet", when="on Friday"))
            self.assertIn(say(words), self.text(page), who)
        self.assertEqual((self.tasks(), self.parts.intake.all()), ([], []))

    def test_a_suspicion_in_an_order_is_saved_nowhere(self):
        _, page = self.say_it("Remind me on Friday to tell the MLRO about Harriet", model=Orders())
        self.assertEqual((page.status_code, self.parts.intake.all(), self.model.sent), (422, [], []))

    # ASK-16

    def several(self):
        found = PretendModel({"Which clients with late payments?": plan("Withdrawal", ("Later than allowed?", "is", "Yes"))})
        return self.say_it("Call all clients with late payments tomorrow", model=Orders(found, group="all clients with late payments", what="Call the client", when="tomorrow"))

    def test_an_order_for_several_clients_shows_the_list_first(self):
        browser, page = self.several()
        self.assertEqual(self.tasks(), [])
        self.assertIn("FW2003", page.text)
        listed = re.findall(r'name="chosen" value="(FW\d+)"', page.text)
        self.assertGreater(len(listed), 1)
        browser.post(page.url.path, data={"do": "confirm", "chosen": ["FW2003", listed[0]], "what": "Call the client", "due": "5 January 2027"})
        self.assertEqual({row[:3] for row in self.tasks()}, {("FW2003", "Call the client", "2027-01-05"), (listed[0], "Call the client", "2027-01-05")})
        decided = [row["decided"] for row in self.rows("suggestions")]
        self.assertEqual((decided.count("Taken"), decided.count("Not used")), (len({"FW2003", listed[0]}), len(listed) - len({"FW2003", listed[0]})))
        self.assertEqual(browser.post(page.url.path, data={"do": "confirm", "chosen": listed, "what": "Call the client", "due": "5 January 2027"}).status_code, 409)
        self.assertEqual(self.sign_in("newjoiner").get(page.url.path).status_code, 404)

    def test_a_list_that_is_not_used_makes_no_task(self):
        browser, page = self.several()
        browser.post(page.url.path, data={"do": "no"})
        self.assertEqual(self.tasks(), [])

    # ASK-14

    def test_a_short_follow_up_question_uses_the_ones_before(self):
        first, second = "Which calls came in November?", "Which calls came in December?"
        found = PretendModel({first: plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2026-11")), second: plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2026-12"))})
        browser, _ = self.say_it(first, model=Orders(found, second))
        _, page = self.say_it("and in December?", browser=browser)
        self.assertIn(second, self.text(page))
        self.assertIn("Date is December 2026", self.text(page))
        self.assertIn(first, next(text for text in self.model.sent if "and in December?" in text))
        self.assertNotIn(first, self.text(page))

    def test_a_follow_up_may_not_bring_a_new_name_and_another_persons_questions_stay_away(self):
        first = "Which calls came in November?"
        found = PretendModel({first: plan("Contact", ("Date", "is", "2026-11")), "and in December?": plan("Contact", ("Date", "is", "2026-12"))})
        browser, _ = self.say_it(first, model=Orders(found, "Which calls did Nadia Brook make?"))
        _, page = self.say_it("and in December?", browser=browser)
        self.assertNotIn("Nadia", self.text(page))
        self.model.sent.clear()
        self.say_it("and in December?", "newbusiness")
        self.assertNotIn(first, " ".join(self.model.sent))

    def test_an_open_client_page_is_the_subject(self):
        question = "When did we last call?"
        browser, page = self.say_it(question, model=PretendModel({question: plan("Contact", ("Direction", "is", "From client"))}), page="FW1017")
        self.assertIn("Colin Strathdee (FW1017)", self.text(page))
        self.assertIn('name="page" value="FW1017"', browser.get("/clients/FW1017").text)
        for other, about in (("How many clients live in Spain?", None), ("When did Harriet last call?", None), ("Who may speak for this client?", "FW1017"), ("What is her phone number?", "FW1017")):
            self.assertEqual(self.parts.asker.subject(other, "FW1017"), about, other)


class CorrectingTest(SavingTest):
    """ASK-22 and F44."""
    def answer(self, question, raw, who="service"):
        self.parts.asker.model.send = self.model = PretendModel({question: raw})
        browser = self.sign_in(who)
        page = self.ask_and_search(browser, question)
        self.model.sent.clear()
        return browser, page

    def form(self, page):
        form = re.search(r'<form method="post" action="/answers/\d+/correct".*?</form>', page.text, re.S)[0]
        sent = {name: unescape(value) for name, value in re.findall(r'<input name="([^"]+)" value="([^"]*)"', form)}
        for name, options in re.findall(r'<select name="([^"]+)">(.*?)</select>', form, re.S):
            sent[name] = unescape((re.findall(r"<option selected>([^<]*)", options) or [""])[0])
        return form, sent

    def test_a_person_changes_one_part_and_the_model_is_not_asked(self):
        browser, page = self.answer("Which withdrawals took 5 days?", plan("Withdrawal", ("Working days taken", "is", "5")))
        _, sent = self.form(page)
        after = browser.post(f"{page.url.path}/correct", data=sent | {"test|0": "more than"})
        self.assertIn("Working days taken more than 5", unescape(after.text))
        self.assertIn("Reading corrected by you", after.text)
        self.assertIn("W020", after.text)
        self.assertEqual(self.model.sent, [])
        self.assertEqual([(row["decided"], row["suggested"], row["changed_to"], row["about"]) for row in self.rows("suggestions")],
                         [("Changed", "Working days taken is 5", "Working days taken more than 5", "The question: Which withdrawals took 5 days?")])

    def test_a_person_removes_a_condition(self):
        browser, page = self.answer("Which phone calls came in December?", plan("Contact", ("How", "is", "Phone"), ("Date", "is", "2026-12"), ("Reason", "is", "Withdrawal")))
        _, sent = self.form(page)
        after = browser.post(f"{page.url.path}/correct", data=sent | {"remove|2": "yes"})
        self.assertNotIn("Reason is Withdrawal.", unescape(after.text).partition("How I read")[2].partition("Correct")[0])
        self.assertEqual([(row["suggested"], row["changed_to"]) for row in self.rows("suggestions")], [("Reason is Withdrawal", "Removed")])

    def test_only_fields_that_the_person_may_see_can_be_picked(self):
        browser, page = self.answer("Tell me about Harriet Colwell", plan("Client", client="Harriet Colwell"), "handler1")
        form, sent = self.form(page)
        for hidden in ("Paper", "Source of wealth", "Expiry date"):
            self.assertNotIn(f"<option>{hidden}", form)
        self.assertEqual(browser.post(f"{page.url.path}/correct", data=sent | {"part": "Paper"}).status_code, 404)
        self.assertEqual(browser.post(f"{page.url.path}/correct", data=sent | {"field|new": "Source of wealth (as told by the client)", "test|new": "contains", "value|new": "sale"}).status_code, 404)
        self.assertEqual(self.sign_in("service").post(f"{page.url.path}/correct", data=sent).status_code, 404)

    def test_a_value_that_does_not_fit_is_explained(self):
        browser, page = self.answer("Which withdrawals took 5 days?", plan("Withdrawal", ("Working days taken", "is", "5")))
        after = browser.post(f"{page.url.path}/correct", data=self.form(page)[1] | {"value|0": "many"})
        self.assertIn("many is not a number", after.text)
        self.assertEqual(self.rows("suggestions"), [])


if __name__ == "__main__":
    unittest.main()
