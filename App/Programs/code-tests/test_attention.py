"""The summary before a call, the Today list, and possible second records. The AI model is a pretend one."""
import json
import re
import unittest
from html import unescape

from test_saving import SavingTest

from app import attention
from app.model import ModelStopped
from app.texts import say

START = {"FW1017", "FW1001", "FW2003", "FW2002", "FW1014", "FW1015"}  # the table in section 9 of the specification


class Writer:
    """A pretend model for the lines. change: what to do with the text of each fact, to let it make a mistake."""
    def __init__(self, change=lambda text: text):
        self.change, self.sent = change, []

    def __call__(self, body):
        text = body["messages"][0]["content"]
        self.sent.append(text)
        return {"message": {"content": json.dumps({"lines": [self.change(one) for one in re.findall(r"^\d+\. (.*)$", text, re.M)]})}}


def stopped(body):
    raise ModelStopped("off")


class AttentionTest(SavingTest):
    def pretend(self, change=lambda text: text):
        self.parts.asker.model.send = model = Writer(change)
        return model

    def today(self, who, path="/"):
        page = unescape(self.sign_in(who).get(path).text)
        return page.partition('id="today"')[2] if path == "/" else page

    def found(self, text):
        return set(re.findall(r'href="/clients/(FW\d+)"', text))

    # Today

    def test_today_shows_exactly_the_clients_of_the_specification(self):
        for who in ("teamleader", "service", "newbusiness", "handler1"):
            self.assertEqual(self.found(self.today(who)), START, who)
        page = self.today("teamleader")
        self.assertIn("21 December 2026", page)
        self.assertIn("Letters in large print", page)

    def test_each_person_sees_only_what_they_may_see(self):
        self.assertEqual(self.found(self.today("payments")), {"FW2003"})
        for who in ("analyst", "marketing", "admin", "headfinance", "dpo"):
            self.assertEqual(self.today(who), "", who)

    def test_late_tasks_and_late_support_checks(self):
        browser = self.sign_in("service")
        browser.post("/tasks", data={"client": "FW1010", "what": "Send the form", "due": "4 January 2027"})
        self.assertNotIn("FW1010", self.found(self.today("teamleader")))
        with self.parts.database.change() as db:
            db.execute("UPDATE tasks SET due = '2026-12-30' WHERE client_id = 'FW1010'")
        self.parts.database.add("support_notes", note_id="S001", client_id="FW1004", support="Longer calls", agreed_on="2025-12-01", next_check="2026-12-01")
        self.assertEqual(self.found(self.today("teamleader")), START | {"FW1010", "FW1004"})
        self.assertIn("FW1010", self.found(self.today("service")))
        self.assertNotIn("FW1010", self.found(self.today("newjoiner")))  # somebody else's task
        self.assertIn("Send the form", unescape(browser.get("/clients/FW1010").text).partition("Coming up")[2].partition("Timeline")[0])

    def test_a_payment_on_hold_is_left_out(self):
        self.assertNotIn("FW1010", self.found(self.today("teamleader")))

    def test_the_ai_writes_the_line_of_each_item(self):
        self.pretend(lambda text: "Please look: " + text)
        self.assertEqual(self.found(self.today("teamleader", "/today")), START)
        self.assertEqual(self.today("teamleader", "/today").count("Please look: "), 4)  # the two about a possible second record use the fixed message
        self.assertNotIn("FW1017", self.today("payments", "/today"))

    # Before you call

    def test_the_first_line_is_about_the_three_promised_call_backs(self):
        model = self.pretend(lambda text: "Three promised call backs were not made." if "call back" in text and "Promised" in text else text)
        lines = re.findall(r"<li>(.*?)</li>", self.today("service", "/clients/FW1017/summary"))
        self.assertTrue(lines[0].startswith("Three promised call backs were not made."), lines[0])
        for contact in ("H056", "H058", "H060"):
            self.assertIn(f'href="/records/contacts/{contact}"', lines[0])
        self.assertLessEqual(len(lines), attention.LINES)
        self.assertTrue(all("href=" in line for line in lines))
        self.today("service", "/clients/FW1017/summary")
        self.assertEqual(len(model.sent), 1)  # the same facts are not written twice

    def test_a_line_that_says_something_else_is_not_shown(self):
        for wrong in ("Four promised call backs were not made.", "Nadia Brook waits for her call back.", "All three promised call backs were made.", ""):
            self.pretend(lambda text: wrong if "Promised" in text else text)
            self.parts.lines.kept.clear()
            page = self.today("service", "/clients/FW1017/summary")
            self.assertIn("Promised call backs that were not made: 3", page, wrong)
            if wrong:
                self.assertNotIn(wrong, page)

    def test_without_the_ai_the_facts_are_there(self):
        self.parts.asker.model.send = stopped
        self.assertIn("Promised call backs that were not made: 3", self.today("service", "/clients/FW1017"))
        self.assertIn("Promised call backs that were not made: 3", self.today("service", "/clients/FW1017/summary"))
        self.assertEqual(self.found(self.today("teamleader", "/today")), START)

    def test_a_hold_uses_the_fixed_words_and_never_reaches_the_ai(self):
        model = self.pretend()
        self.assertIn(say("hold_reason_not_shown"), self.today("service", "/clients/FW1010/summary"))
        self.assertNotIn("hold", "".join(re.findall(r"^\d+\. .*$", "".join(model.sent), re.M)).lower())

    def test_payments_gets_no_summary(self):
        page = self.today("payments", "/clients/FW2003")
        self.assertNotIn("Before you call", page)
        self.assertNotIn("Needs attention", page)
        self.assertEqual(self.sign_in("payments").get("/clients/FW2003/summary").status_code, 404)
        self.assertEqual(self.sign_in("analyst").get("/clients/FW2003/summary").status_code, 403)

    # Two records of one person

    def decide(self, who="service", **sent):
        return self.sign_in(who).post("/clients/FW1014/same", data={"other": "FW1015", "decision": "same", "reason": "She told us on the phone"} | sent)

    def test_same_person_links_both_pages_and_joins_nothing(self):
        self.assertIn("Grace Mary Hollinshead", self.today("service", "/clients/FW1014"))
        before = {part: self.rows(part) for part in ("clients", "people", "contacts", "papers")}
        self.decide()
        for one, other in (("FW1014", "FW1015"), ("FW1015", "FW1014")):
            page = self.today("service", f"/clients/{one}")
            self.assertIn(f'<a href="/clients/{other}">', page)
            self.assertIn("She told us on the phone", page)
        self.assertEqual({part: self.rows(part) for part in before}, before)
        self.assertEqual(self.found(self.today("teamleader")), START - {"FW1014", "FW1015"})
        self.assertEqual([(row["detail"], row["decided"], row["made_by"]) for row in self.rows("suggestions")], [("Same person?", "Taken", "Fixed rule")])

    def test_different_persons_are_not_asked_again_and_a_decision_can_be_changed(self):
        self.decide(decision="different")
        self.assertNotIn("/clients/FW1015", self.today("service", "/clients/FW1014"))
        self.decide()
        self.assertIn("/clients/FW1015", self.today("service", "/clients/FW1014"))

    def test_a_reason_is_needed_and_only_for_two_records_that_may_be_the_same(self):
        self.assertIn(say("same_reason_needed"), unescape(self.decide(reason=" ").text))
        self.assertEqual(self.decide(other="FW1001").status_code, 404)
        self.assertEqual(self.decide("handler1").status_code, 404)
        self.assertEqual(self.found(self.today("teamleader")), START)

    # The filter of the timeline

    def test_the_timeline_can_show_one_kind(self):
        page = self.today("service", "/clients/FW2003?show=Payments").partition('id="timeline"')[2].partition("Linked people")[0]
        self.assertIn("30,000 pounds", page)
        self.assertNotIn("From client", page)


if __name__ == "__main__":
    unittest.main()
