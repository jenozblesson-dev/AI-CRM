"""The clock of the test copy."""
from datetime import date
from unittest import mock

from helpers import AppTest, unittest

from app import rules, steps


class TheTestCopy(AppTest):
    def setUp(self):
        super().setUp()
        self.browser_of_the_head = self.sign_in("headnewbusiness")

    def copy(self):
        return self.parts.copy.parts()

    def sent(self, client_id):
        copy = self.copy()
        number = next(row["application_id"] for row in copy.database.rows("applications") if row["client_id"] == client_id)
        return [(row["kind"], row["sent_on"]) for row in copy.database.rows("messages") if row["application_id"] == number and row["message_state"] == "Sent"]

    def test_the_clock_moves_only_in_the_test_copy(self):
        """TST-02, and the first half of G3"""
        page = self.browser_of_the_head.post("/tests/copy/fill").text
        self.assertIn("Date in the test copy: <strong>4 January 2027", page)
        self.assertEqual((len(self.copy().database.rows("applications")), self.sent("FW1016")), (26, [("M1", "2027-01-04")]))
        self.assertIn("Waits in the CRM until a person confirms the scan: FW3002", page)
        self.assertIn("5 January 2027", self.browser_of_the_head.post("/tests/copy/next").text)
        page = self.browser_of_the_head.post("/tests/copy/date", data={"to": "2027-01-20"}).text
        self.assertIn("Date in the test copy: <strong>20 January 2027", page)
        self.assertEqual(self.sent("FW1016"), [("M1", "2027-01-04"), ("M3", "2027-01-11"), ("M4", "2027-01-18")])
        self.assertEqual((self.parts.today(), self.parts.database.rows("messages"), self.parts.crm.new_clients()), (date(2027, 1, 4), [], ["FW1016"]))
        for wrong in ("2027-01-20", "2027-01-04", "", "soon"):
            self.assertIn("Please choose a day after the date in the test copy.", self.browser_of_the_head.post("/tests/copy/date", data={"to": wrong}).text)
        self.assertIn("4 January 2027", self.browser_of_the_head.post("/tests/copy/fill").text)

    def test_only_the_head_of_new_business_moves_it(self):
        for name in ("newbusiness", "service", "headcompliance", "admin"):
            browser = self.sign_in(name)
            self.assertEqual([browser.get("/tests/copy").status_code] + [browser.post(f"/tests/copy/{what}").status_code for what in ("fill", "next", "date")], [404] * 4, name)
        self.assertFalse(self.parts.copy.exists)

    def test_a_problem_with_one_client_does_not_stop_the_clock(self):
        """As with the app running: the others go on, and the page says that something went wrong."""
        self.browser_of_the_head.post("/tests/copy/fill")
        real, failed = steps.run_once, []

        def once(parts):
            real(parts)
            if not failed:
                failed.append(1)
                raise ExceptionGroup("One client", [ValueError("x")])
        with mock.patch.object(steps, "run_once", once), self.assertLogs(level="ERROR"):
            page = self.browser_of_the_head.post("/tests/copy/date", data={"to": "2027-01-11"}).text
        self.assertIn("Date in the test copy: <strong>11 January 2027", page)
        self.assertIn("Something went wrong on 5 January 2027", page)
        self.assertEqual(self.sent("FW1016"), [("M1", "2027-01-04"), ("M3", "2027-01-11")])

    def test_a_year_without_bank_holidays_is_not_guessed(self):
        self.browser_of_the_head.post("/tests/copy/fill")
        with mock.patch("app.main.dates.add_working_days", side_effect=rules.NoRule("Bank holidays", "2028")):
            self.assertIn("There is no rule yet for", self.browser_of_the_head.post("/tests/copy/next").text)


if __name__ == "__main__":
    unittest.main()
