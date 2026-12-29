"""Who opens the section (ACC-04, and the first part of ACC-01). The CRM signs people in."""
from html import escape

import openpyxl
from helpers import AppTest, unittest

from app import accounts, steps
from app.main import LOCKED, NOTHING_FOUND, STAFF

SEE_APPLICATIONS = {"newbusiness", "headnewbusiness", "service", "newjoiner", "teamleader", "clientcare", "handler1", "handler2", "complaints", "headservice",
                    "amlanalyst", "senioraml", "mlro", "headcompliance"}
SEE_NONE = {"analyst", "marketing", "admin", "payments", "headfinance"}


class ThePeople(AppTest):
    def test_the_list_of_the_company_has_the_people_that_these_tests_know(self):
        self.assertEqual({row[0] for row in self.parts.staff.rows()}, SEE_APPLICATIONS | SEE_NONE | {"dpo", "leaver"})

    def test_nobody_and_a_closed_account_open_nothing(self):
        for name in (None, "leaver", "nobody"):
            for address in ("/", "/applications", "/applications/AP-0001", "/please-check"):
                answer = self.browser(name).get(address)
                self.assertEqual((answer.status_code, answer.text), (403, LOCKED), (name, address))

    def test_a_change_in_the_list_counts_at_once(self):
        file = self.folder / "staff.xlsx"
        book = openpyxl.load_workbook(STAFF)
        book.save(file)
        staff = accounts.Staff(file)
        self.assertEqual(staff.get("service")["job"], "Customer Services adviser")
        row = next(row for row in book["Staff"].iter_rows(min_row=2) if row[0].value == "service")
        row[4].value = "Closed"
        book.save(file)
        self.assertIsNone(staff.get("service"))


class SeeingApplications(AppTest):
    def setUp(self):
        super().setUp()
        steps.run_once(self.parts)

    def test_new_business_sees_rowan_ackerley(self):
        page = self.sign_in("newbusiness").get("/applications").text
        for words in ("AP-0001", "Rowan Ackerley", "Investment Account", "<td>25</td>"):  # 25 days since 10 December 2026
            self.assertIn(words, page)

    def test_each_job_sees_the_list_or_a_clear_message(self):
        for name in SEE_APPLICATIONS | SEE_NONE:
            with self.subTest(name):
                answer = self.sign_in(name).get("/applications")
                self.assertEqual((answer.status_code, "Rowan Ackerley" in answer.text, LOCKED in answer.text),
                                 (200, True, False) if name in SEE_APPLICATIONS else (403, False, True))

    def test_a_direct_link_is_refused_in_the_same_way(self):
        self.assertEqual(self.sign_in("admin").get("/applications/AP-0001").status_code, 403)
        page = self.sign_in("service").get("/applications/AP-0001")
        self.assertEqual((page.status_code, "Rowan Ackerley" in page.text), (200, True))

    def test_a_job_that_is_not_in_the_table_sees_nothing_of_pa_01(self):
        """ACC-06, G33. That the try is in the record comes with story 9."""
        client_id = self.add_practice_client(1)
        steps.take_over(self.parts, client_id)
        for name in ("payments", "headfinance"):
            browser = self.sign_in(name)
            for address in ("/", "/applications", "/applications?find=Orchardleigh", "/applications/AP-0002", "/applications/AP-0002/form", "/please-check", "/tests"):
                page = browser.get(address)
                self.assertNotIn("Orchardleigh", page.text)
                self.assertIn(page.status_code, (403, 404), (name, address))

    def test_an_unknown_number_says_that_nothing_was_found(self):
        page = self.sign_in("newbusiness").get("/applications/AP-9999")
        self.assertEqual((page.status_code, escape(NOTHING_FOUND) in page.text), (404, True))

    def test_the_data_protection_officer_must_name_one_person(self):
        browser = self.sign_in("dpo")
        self.assertNotIn("Rowan Ackerley", browser.get("/applications").text)
        self.assertIn("Rowan Ackerley", browser.get("/applications", params={"find": "rowan ackerley"}).text)

    def test_text_from_a_record_cannot_become_part_of_the_page(self):
        client = self.parts.crm.client("FW1016")["client"]
        self.parts.crm.change("FW1016", client=client | {"client_name": "<script>x</script>"})
        self.assertNotIn("<script>x", self.sign_in("newbusiness").get("/applications").text)


if __name__ == "__main__":
    unittest.main()
