"""The numbers of a tax year that are not known yet."""
import json
from datetime import date
from unittest import mock

from helpers import PRACTICE, unittest
from test_opening import APPROVED, CHECKING, WithTheAmlTeam

from app import answers, checking, gate, rules, steps

NUMBERS = "isa_year", "pension_year", "pension_tax_relief"
MISSING = "There is no rule yet for the tax year 2027 to 2028"
TOLD = "The yearly limits end on 5 April 2027. Please ask the Payments Manager for the new ones. They must be added here too."


class TheNewTaxYear(WithTheAmlTeam):
    """G67"""
    def setUp(self):
        super().setUp()
        documents = mock.patch("app.library.problems", return_value=[])
        documents.start()
        self.addCleanup(documents.stop)

    def gaps(self, number):
        return [row["what"] for row in checking.open_ones(self.parts) if row["application_id"] == number and MISSING in row["what"]]

    def change_form(self, application, **form):
        with self.parts.database.change() as db:
            for key, value in form.items():
                db.execute(f'UPDATE form_details SET "{key}" = ? WHERE application_id = ?', [value, application])

    def on_day(self, *day):
        self.day = date(2027, *day)
        for _ in range(2):
            steps.run_once(self.parts)

    def with_new_numbers(self):
        for name, value in zip(NUMBERS, (21000, 61000, 20), strict=True):
            self.add_value(name, "2027-04-06", value)

    def test_the_numbers_have_an_empty_entry(self):
        for name in NUMBERS:
            self.assertEqual(rules.load()["rules"][name]["values"][-1], {"from": "2027-04-06", "value": None})
            with self.assertRaises(rules.NoRule):
                rules.value(name, date(2027, 4, 6))

    def test_the_head_is_told_2_months_before(self):
        for day, there in ((2, 5), False), ((2, 6), True), ((4, 5), True), ((4, 6), True):
            self.day = date(2027, *day)
            with self.subTest(day):
                self.assertEqual([TOLD in self.tasks(name) for name in ("headnewbusiness", "newbusiness", "mlro")], [there, False, False])
        self.with_new_numbers()
        self.assertNotIn("The yearly limits end", self.tasks("headnewbusiness"))
        self.day = date(2028, 2, 6)
        self.assertIn("The yearly limits end on 5 April 2028.", self.tasks("headnewbusiness"))

    def test_one_missing_number_is_enough(self):
        self.day = date(2027, 2, 6)
        for name in NUMBERS[1:]:
            self.add_value(name, "2027-04-06", 20)
        self.assertIn(TOLD, self.tasks("headnewbusiness"))

    def test_each_row_of_the_table(self):
        """The photo ID is missing in each application, so none of them is with the AML team or open on 6 April."""
        single, monthly, transfer = "Single payment", "Monthly payment", "Transfer from another provider"
        rows = {"ISA": (1, dict(tax_year="2027 to 2028"), True), "small ISA": (9, dict(tax_year="2027 to 2028", first_amount=100), True), "ISA transfer": (23, dict(tax_year="2027 to 2028", first_kind=transfer, first_amount=90000), False),
                "ISA of this year": (10, dict(tax_year="2026 to 2027"), False),
                "pension": (8, dict(first_kind=single, first_amount=1000), True), "monthly pension": (11, dict(first_kind=monthly, first_amount=200), False), "pension transfer": (15, dict(first_kind=transfer, first_amount=90000), False),
                "account": (3, {}, False)}
        numbers = {}
        for name, (client, form, _) in rows.items():
            papers = [one for one in self.practice(client)["papers"] if one["type"] in ("Application form", "Proof of address")]
            numbers[name] = self.case(client, CHECKING, crm={"papers": papers})
            self.change_form(numbers[name], **form)
        self.on_day(4, 5)
        self.assertEqual({name for name, number in numbers.items() if self.gaps(number)}, {"ISA", "small ISA"})
        self.on_day(4, 6)
        for name, (_, _, waits) in rows.items():
            with self.subTest(name):
                self.assertEqual(bool(self.gaps(numbers[name])), waits)
                self.assertEqual(self.stage(numbers[name]) == "Needs New Business", waits or name == "pension")
                for page in self.page("newbusiness", numbers[name]), str([row["words"] for row in self.rows("messages") if row["application_id"] == numbers[name]]):
                    self.assertNotRegex(page, "20,000|60,000|48,000")
        self.with_new_numbers()
        self.on_day(4, 6)
        self.assertEqual({name for name, number in numbers.items() if self.gaps(number)}, set())

    def test_a_pension_that_was_approved_before(self):
        """Opening check 4 names the missing number, and the account opens by itself when it is there."""
        number = self.case(11, CHECKING, crm={"papers": self.papers("2026-12-20")})
        self.assertEqual(self.stage(number), "Being checked")
        self.change_form(number, first_kind="Single payment", first_amount=6000)
        self.parts.crm.change("FW3011", papers=self.papers("2027-04-01"))
        self.parts.aml.prepare("FW3011", [APPROVED])
        self.on_day(4, 6)
        self.assertEqual(self.account(number), ("Ready to open", None, "Not open yet"))
        [check] = [one for one in self.checks() if "check 4" in one]
        self.assertIn(MISSING, check)
        self.assertNotRegex(self.page("newbusiness", number) + self.tasks("newbusiness"), "60,000|48,000")
        self.with_new_numbers()
        self.on_day(4, 6)
        self.assertEqual(self.account(number)[0], "Open")

    def test_an_older_question_about_the_product(self):
        """The message to the client would need the missing number, so none is prepared. The page names what is missing in the other question."""
        number = self.case(18, CHECKING)
        [finding] = [row for row in checking.open_ones(self.parts) if row["application_id"] == number]
        self.on_day(4, 6)
        self.assertEqual(len(self.gaps(number)), 1)
        page = self.sign_in("newbusiness").get(f"/please-check/{finding['finding_id']}")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("Message to the client", page.text)
        self.assertIn("75 years old", page.text)

    def test_a_question_with_the_old_number_goes(self):
        """The most that needs no person is worked out again with the new number."""
        number = self.case(11, CHECKING)
        self.change_form(number, first_kind="Single payment", first_amount=59000)
        for day, words in ((4, 5), "48,000"), ((4, 6), MISSING):
            self.on_day(*day)
            page = self.sign_in("newbusiness").get("/please-check").text
            self.assertEqual(("48,000" in page, MISSING in page), (words == "48,000", words == MISSING))
        self.with_new_numbers()
        self.on_day(4, 6)
        self.assertIn("48,800", self.sign_in("newbusiness").get("/please-check").text)

    def with_a_large_payment(self, *answers):
        """PA-11 with a single payment of 50,000 pounds. The photo ID comes later."""
        number = self.case(11, *answers, crm={"papers": [one for one in self.papers("2026-12-20") if one["type"] != "Driving licence"]})
        self.change_form(number, first_kind="Single payment", first_amount=50000)
        self.parts.crm.change("FW3011", papers=self.papers("2026-12-20"))
        steps.run_once(self.parts)
        return number

    def limits(self, number):
        """The questions about the most that needs no person: (open, decision)"""
        return [(row["decided_on"] is None, row["decision"]) for row in self.rows("findings") if row["application_id"] == number and row["finding_kind"] == checking.PRODUCT and "tax relief" in row["what"] and MISSING not in row["what"]]

    def the_same_numbers(self):
        for name, value in zip(NUMBERS, (20000, 60000, 20), strict=True):
            self.add_value(name, "2027-04-06", value)
        steps.run_once(self.parts)

    def test_an_open_question_about_the_old_limit(self):
        """The first application of G68"""
        number = self.with_a_large_payment(CHECKING)
        self.on_day(4, 5)
        finding, browser = checking.open_ones(self.parts)[0]["finding_id"], self.sign_in("newbusiness")
        words = answers.prepared(self.parts, self.application(number), checking.one(self.parts, finding)).words
        self.assertIn("48,000", browser.get(f"/please-check/{finding}").text)
        self.day = date(2027, 4, 6)  # the page is still open, and the tool had no round yet
        browser.post(f"/please-check/{finding}", data={"send": "yes", "words": words})
        self.assertNotIn(words, [row["words"] for row in self.rows("messages")])
        self.on_day(4, 6)
        self.assertEqual((self.limits(number), len(self.gaps(number))), ([(False, checking.GONE)], 1))
        self.the_same_numbers()
        browser.post(f"/please-check/{finding}", data={"send": "yes", "words": words})
        self.assertNotIn(words, [row["words"] for row in self.rows("messages")])
        self.assertEqual((self.limits(number), self.gaps(number)), ([(False, checking.GONE), (True, None)], []))

    def test_a_decision_about_the_limit_counts_for_its_tax_year(self):
        """The second application of G68"""
        number = self.with_a_large_payment(CHECKING)
        self.on_day(3, 10)
        self.decide(choice="may")
        self.parts.crm.change("FW3011", papers=self.papers("2027-03-01"))
        self.on_day(3, 10)
        self.assertEqual(self.stage(number), "Being checked")
        with mock.patch.object(gate, "may_work_alone", side_effect=lambda parts, job: job != gate.OPENING):
            self.parts.aml.prepare("FW3011", [APPROVED])
            self.on_day(4, 5)
        [check] = self.checks()
        self.assertEqual((self.stage(number), check.split(" is ")[0]), ("Ready to open", "Automatic opening"))  # only the switch. The decision counts for check 4
        self.on_day(4, 6)
        self.assertEqual((self.stage(number), len(self.gaps(number)) > 0), ("Ready to open", True))
        self.the_same_numbers()
        steps.run_once(self.parts)
        self.assertEqual((self.account(number), self.limits(number), self.gaps(number)), (("Ready to open", None, "Not open yet"), [(False, checking.MAY_HOLD), (True, None)], []))
        question = next(row for row in checking.open_ones(self.parts) if row["finding_kind"] == checking.PRODUCT)["finding_id"]
        browser = self.sign_in("headnewbusiness")
        browser.get(f"/please-check/{question}")
        browser.post(f"/please-check/{question}", data={"choice": "may"})
        steps.run_once(self.parts)
        self.assertEqual(self.account(number)[0], "Open")

    def papers(self, day):
        """The papers of PA-11, with a bill of this day."""
        return [one | {"issue_date": day, "read": one["read"] | {"issue_date": day}} if one["type"] == "Proof of address" else one for one in self.practice(11)["papers"]]

    def practice(self, number):
        return json.loads(PRACTICE.read_text(encoding="utf-8"))[f"PA-{number:02d}"]


if __name__ == "__main__":
    unittest.main()
