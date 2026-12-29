"""Each person sees only what the table in section 5 of the specification allows."""
import re
import unittest

from helpers import AppTest

from app import access, records
from app.rules import value
from app.texts import say

# The table in section 5, written out again here and not taken from the app
FULL = "ABCDEF"
TABLE = {
    "service": "ABCDE", "newjoiner": "ABCDE", "teamleader": "ABCDE", "clientcare": "ABCDE",
    "newbusiness": FULL, "headnewbusiness": FULL,
    "handler1": "ABCD", "handler2": "ABCD", "complaints": "ABCD", "headservice": "ABCD",
    "amlanalyst": FULL, "senioraml": FULL, "mlro": FULL, "headcompliance": "ABCD", "dpo": FULL,
    "payments": "AD", "analyst": "", "marketing": "", "admin": "", "headfinance": "",
}
# One thing from each group on the page of FW1006, that is nowhere else on it
SEEN = {"A": "viktor.dressen@mail.example", "B": "Asked how to add a new bank account.", "D": "240,000", "E": "/papers/D2012", "F": "printing business"}


class TableTest(AppTest):
    def test_each_account_has_exactly_the_groups_of_the_table(self):
        listed = {row[0] for row in self.parts.staff_list} - {"leaver"}
        self.assertEqual(set(TABLE), listed)
        self.set_up()
        for name, groups in TABLE.items():
            self.assertEqual("".join(sorted(access.of(self.parts.staff.get(name)).groups)), groups, name)

    def test_a_job_that_is_not_in_the_table_sees_nothing(self):
        self.assertEqual(access.of({"job": "Window cleaner"}).groups, frozenset())

    def test_nobody_gets_the_aml_group(self):
        self.assertFalse(any("G" in groups for groups in value("who_sees_what").values()))


class RecordsTest(AppTest):
    """The access is checked in the search itself, before a page or the AI model gets anything."""

    def find(self, name, part, **where):
        if not self.parts.staff.are_set_up():
            self.set_up()
        return self.parts.records.find(part, access.of(self.parts.staff.get(name)), **where)

    def test_a_field_that_a_person_may_not_see_is_not_in_the_result(self):
        for name, groups in TABLE.items():
            if groups:
                with self.subTest(name):
                    found = self.find(name, "clients", client_id="FW1006")[0]
                    self.assertEqual("source_of_wealth" in found, "F" in groups)
                    self.assertEqual("amount" in found, "D" in groups)

    def test_a_part_that_a_person_may_not_see_is_refused(self):
        with self.assertRaises(records.Hidden):
            self.find("handler1", "papers", client_id="FW1006")
        with self.assertRaises(records.Hidden):
            self.find("marketing", "clients")

    def test_nobody_can_search_by_a_field_that_they_may_not_see(self):
        with self.assertRaises(records.Hidden):
            self.find("service", "clients", source_of_wealth="Salary as a bus driver.")

    def test_papers_about_the_money_are_left_out_for_customer_services(self):
        self.assertEqual(len(self.find("service", "papers")), 132)
        self.assertEqual(len(self.find("newbusiness", "papers")), 146)
        self.assertNotIn("Source of wealth evidence", {row["type"] for row in self.find("service", "papers", client_id="FW1006")})

    def test_an_old_value_of_a_hidden_field_is_hidden_too(self):
        self.parts.database.add("changes", change_id="V001", client_id="FW1006", field="Source of wealth (as told by the client)", old_value="Secret", new_value="Other")
        self.parts.database.add("changes", change_id="V002", client_id="FW1006", field="Phone number", old_value="1", new_value="2")
        self.assertEqual([row["change_id"] for row in self.find("service", "changes")], ["V002"])
        self.assertEqual(len(self.find("newbusiness", "changes")), 2)

    def test_the_data_protection_officer_can_only_search_one_client_at_a_time(self):
        with self.assertRaises(records.OnePersonAtATime):
            self.find("dpo", "withdrawals")
        self.assertEqual(len(self.find("dpo", "withdrawals", client_id="FW2001")), 2)


class PagesTest(AppTest):
    def test_the_client_page_shows_each_person_only_their_groups(self):
        for name, groups in TABLE.items():
            answer = self.sign_in(name).get("/clients/FW1006")
            with self.subTest(name):
                self.assertEqual(answer.status_code, 200 if groups else 403)
                for group, words in SEEN.items():
                    self.assertEqual(words in answer.text, group in groups, f"group {group}")
                self.assertNotIn("Last rating", answer.text)

    def test_payments_sees_the_client_and_the_payments_and_nothing_else(self):
        """The page of F34. The questions and the refused contact follow in later stories."""
        page = self.sign_in("payments").get("/clients/FW2003").text
        self.assertIn("morag.kinloch@mail.example", page)
        self.assertIn("30,000 pounds asked for.", page)
        self.assertNotIn("Asked for the current value of the account", page)
        for heading in ("Support needed", "Who may speak for this client", "Papers"):
            self.assertNotIn(f"<h2>{heading}</h2>", page)

    def test_a_link_to_a_paper_checks_the_access_first(self):
        wealth, passport = "/papers/D2014", "/papers/D2012"  # both of FW1006
        for name, groups in TABLE.items():
            browser = self.sign_in(name)
            with self.subTest(name):
                for address, group in ((wealth, "F"), (passport, "E")):
                    answer = browser.get(address)
                    self.assertEqual(answer.status_code, 200 if group in groups else 403 if not groups else 404, address)
                    self.assertEqual(answer.content.startswith(b"%PDF"), group in groups)

    def test_a_paper_that_does_not_exist_looks_the_same_as_a_hidden_one(self):
        browser = self.sign_in("service")
        hidden, none = browser.get("/papers/D2014"), browser.get("/papers/D9999")
        self.assertEqual((hidden.status_code, hidden.text), (none.status_code, none.text))

    def test_the_list_holds_all_39_open_clients(self):
        page = self.sign_in("service").get("/clients").text
        self.assertEqual(len(set(re.findall(r'href="/clients/(FW\d{4})"', page)) - {"FW1016"}), 39)
        self.assertNotIn('href="/clients/FW1016"', page)  # a possible client

    def test_a_client_is_found_by_name_number_phone_or_linked_person(self):
        browser = self.sign_in("service")
        for words, client in (("colwell", "FW1001"), ("FW1017", "FW1017"), ("07700 900101", "FW1001"), ("priti sandhar", "FW1022"), ("dresen victor", "FW1007")):
            page = browser.get("/clients", params={"find": words}).text
            self.assertEqual(set(re.findall(r'href="/clients/(FW\d{4})"', page)), {client}, words)
        self.assertIn("No record that you can open fits this search.", browser.get("/clients", params={"find": "zzz"}).text)

    def test_the_data_protection_officer_gets_no_list(self):
        browser = self.sign_in("dpo")
        self.assertNotIn("/clients/FW", browser.get("/clients").text)
        self.assertIn("/clients/FW2001", browser.get("/clients", params={"find": "Priya Nambiar"}).text)
        several = browser.get("/clients", params={"find": "Grace"}).text
        self.assertNotIn("Hollinshead", several)
        self.assertIn("2 clients fit", several)

    def test_staff_without_client_access_see_the_message_and_no_client(self):
        for name in ("analyst", "marketing", "admin", "headfinance"):
            browser = self.sign_in(name)
            for address in ("/", "/clients", "/clients?find=Colwell", "/clients/FW1001"):
                page = browser.get(address).text
                self.assertIn(say("no_client_access"), page)
                self.assertNotIn("Colwell", page.replace('value="Colwell"', ""))

    def test_what_nobody_recorded_is_shown_as_not_recorded(self):
        page = self.sign_in("service").get("/clients/FW2001").text
        self.assertRegex(page, r"<dt>Amount \(pounds\)</dt><dd class=.none.>Not recorded</dd>")

    def test_a_payment_on_hold_gives_no_reason(self):
        for name in ("service", "newbusiness", "mlro"):
            self.assertIn("On hold. Reason not shown", self.sign_in(name).get("/clients/FW1010").text)

    def test_the_page_says_that_other_tools_do_not_see_changes_yet(self):
        self.assertIn("does not show in the other tools yet", self.sign_in("service").get("/clients/FW1001").text)

    def test_text_in_a_record_cannot_change_the_page(self):
        self.parts.database.add("contacts", contact_id="H999", client_id="FW1001", date="2027-01-04", how="Email", what_was_said="<script>alert(1)</script><b>x</b>")
        page = self.sign_in("service").get("/clients/FW1001").text
        self.assertIn("&lt;script&gt;alert(1)", page)
        self.assertNotIn("<b>x</b>", page)

    def test_every_page_says_that_it_is_made_up(self):
        browser = self.sign_in("service")
        for address in ("/", "/clients", "/clients/FW1001", "/papers/none"):
            self.assertIn("Made-up company and data. Personal project.", browser.get(address).text)


if __name__ == "__main__":
    unittest.main()
