"""Second checks, the two switches and the page "Added by the AI"."""
from helpers import unittest
from test_opening import APPROVED, CHECKING, WithTheAmlTeam

from app import checking, steps

PAGE = "/done-by-the-ai"


class TheSwitches(WithTheAmlTeam):
    def switch(self, name, **answer):
        return self.sign_in(name).post(f"{PAGE}/switch", data=answer)

    def test_only_the_head_uses_them(self):
        """G22 and AUT-03"""
        self.switch("headnewbusiness", job="ONB-2", put="Off")
        self.case(1, APPROVED)
        self.assertEqual(self.stage(), "Ready to open")
        for name in "newbusiness", "headcompliance", "service":
            self.assertEqual(self.switch(name, job="ONB-2", put="On", reason="It was a test").status_code, 404)
        steps.run_once(self.parts)
        self.assertEqual(self.stage(), "Ready to open")
        self.switch("headnewbusiness", job="ONB-2", put="On", reason="It was a test")
        steps.run_once(self.parts)
        self.assertEqual((self.stage(), checking.open_ones(self.parts)), ("Open", []))

    def test_on_again_only_with_a_reason(self):
        """The second half of G40, and AUT-08"""
        self.switch("headnewbusiness", job="ONB-2", put="Off")
        for reason in "", "Because I say so":
            self.assertIn("Please choose why", self.switch("headnewbusiness", job="ONB-2", put="On", reason=reason).text)
        self.assertEqual([row["put"] for row in self.rows("switch_uses")], ["Off"])
        self.switch("headnewbusiness", job="ONB-2", put="On", reason="It was a test")
        self.assertEqual([(row["switch"], row["put"], row["used_by"], row["used_at"][:10], row["reason"]) for row in self.rows("switch_uses")],
                         [("Automatic opening", "Off", "Sunita Perrow", "2027-01-04", None), ("Automatic opening", "On", "Sunita Perrow", "2027-01-04", "It was a test")])
        page = self.sign_in("headcompliance").get(PAGE).text
        self.assertIn("by Sunita Perrow: It was a test", page)
        self.assertNotIn("Switch it", page)

    def test_the_messages_switch(self):
        self.switch("headnewbusiness", job="ONB-1", put="Off")
        self.case(1, APPROVED)
        self.assertEqual((self.stage(), self.sent("AP-0002"), len(self.waiting())), ("Open", [], 1))


class SecondChecks(WithTheAmlTeam):
    def marked(self, what):
        return [row["second_check"] == "Second check needed" for row in self.rows("ai_saves") if row["what_was_done"].startswith(what)]

    def test_the_first_and_the_sixth(self):
        """G23 and AUT-02"""
        for number in (1, 3, 4, 5, 6, 7):
            self.case(number, APPROVED)
        self.assertEqual(self.marked("Opened the account"), [True, False, False, False, False, True])
        self.assertEqual(self.marked("Sent M1"), [True, False, False, False, False, True, False])
        self.assertFalse(any(self.marked("Sent M6") + self.marked("Read")))
        self.assertIn("4 second checks wait", self.tasks("headnewbusiness"))
        self.assertNotIn("second check", self.tasks("newbusiness"))

    def test_the_first_closing_has_the_mark(self):
        self.days((1, 4), (2, 3))
        self.assertEqual(self.marked("Closed the application"), [True])

    def test_wrong_needs_a_kind(self):
        """The first half of G40, and AUT-07"""
        self.case(1, APPROVED)
        line = next(row["line_number"] for row in self.rows("ai_saves") if row["what_was_done"] == "Opened the account")
        address, head = f"{PAGE}/{line}", self.sign_in("headnewbusiness")
        page = head.get(address).text
        self.assertEqual(page.count('name="mistake"'), 9)
        self.assertNotRegex(page, "<textarea|type=\"text\"|<input name")
        self.assertIn("6 January 2027", head.get(PAGE).text)
        for answer, words in ({}, "Please choose Right or Wrong."), ({"result": "Wrong"}, "Please choose the kind of mistake."), ({"result": "Wrong", "mistake": "I do not trust this client"}, "Please choose the kind of mistake."):
            self.assertIn(words, head.post(address, data=answer).text)
        self.assertEqual(self.sign_in("headcompliance").post(address, data={"result": "Right"}).status_code, 404)
        self.assertEqual(self.rows("second_checks"), [])
        head.post(address, data={"result": "Wrong", "mistake": "Wrong detail"})
        [check] = self.rows("second_checks")
        self.assertEqual((check["line_number"], check["check_result"], check["mistake"], check["checked_by"], check["checked_on"][:10]), (line, "Wrong", "Wrong detail", "Sunita Perrow", "2027-01-04"))
        self.assertIn("already done", head.post(address, data={"result": "Right"}).text)
        self.assertIn("Wrong (Wrong detail). Sunita Perrow", self.sign_in("headcompliance").get(address).text)


class ThePage(WithTheAmlTeam):
    def test_a_line_has_all_8_lines_and_the_5_facts(self):
        """AUT-01"""
        self.case(1, APPROVED)
        head = self.sign_in("headnewbusiness")
        for row in self.rows("ai_saves"):
            page = head.get(f"{PAGE}/{row['line_number']}").text
            for field in self.parts.database.fields.parts["ai_saves"].fields.values():
                self.assertIn(f"<dt>{field.name}</dt>", page)
            self.assertNotIn("None</dd>", page)

    def test_compliance_sees_that_a_value_was_changed_and_not_the_value(self):
        """The part of G38 about a value"""
        self.case(1, CHECKING, first_amount=6000)
        self.decide(answer="5,000")
        [line] = self.rows("suggestions")
        for name, sees in ("headnewbusiness", True), ("headcompliance", False):
            browser = self.sign_in(name)
            for address in PAGE, f"{PAGE}/{line['line_number']}":
                page = browser.get(address).text
                self.assertEqual(("6,000" in page, "Hidden" in page), (sees, not sees), (name, address))
                self.assertIn("Changed", page)
        self.assertNotIn("Gethin Rowe", self.sign_in("headnewbusiness").get(PAGE).text)

    def test_nobody_else_opens_it(self):
        self.case(1, APPROVED)
        self.assertEqual([self.sign_in(name).get(address).status_code for name in ("newbusiness", "service", "mlro", "dpo", "admin") for address in (PAGE, f"{PAGE}/1")], [404] * 10)
        self.assertEqual(self.sign_in("headnewbusiness").get(f"{PAGE}/999").status_code, 404)


if __name__ == "__main__":
    unittest.main()
