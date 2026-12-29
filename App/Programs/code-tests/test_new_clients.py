"""The section "New clients". Rowan Ackerley, FW1016, is the possible client of the starting data."""
import json
import re
import unittest
from html import unescape

from helpers import AppTest

from app import access, possible, search
from app.records import Hidden
from app.texts import say

ROWAN = "FW1016"
SEE_ALL = ("newbusiness", "headnewbusiness", "amlanalyst", "senioraml", "mlro")
SEE_LITTLE = ("service", "newjoiner", "teamleader", "clientcare", "handler1", "complaints", "headservice", "headcompliance")
EMAIL = dict(how="Email", direction="From client", what_was_said="Here is my bank statement, as you asked", reason="Other", written_by="Incoming post")


class PossibleTest(AppTest):
    def of(self, name):
        return access.of({"name": name, "job": next(row[2] for row in self.parts.staff_list if row[0] == name)})

    def find(self, name, part, **where):
        return self.parts.records.find(part, self.of(name), **where)

    def contact(self, number="H900", item=None, **details):
        with self.parts.database.change() as db:
            self.parts.database.add_inside(db, "contacts", of_item=item, contact_id=number, client_id=ROWAN, date="2027-01-04", **details)

    def paper(self):
        with self.parts.database.change() as db:
            self.parts.database.add_inside(db, "papers", paper_id="D900", client_id=ROWAN, type="Passport", file="D900.pdf", original_by_post="No")

    def status(self, words):
        with self.parts.database.change() as db:
            db.execute("UPDATE clients SET status = ? WHERE client_id = ?", (words, ROWAN))


class InTheSearch(PossibleTest):
    """S1."""
    def test_new_business_and_the_aml_team_see_the_whole_record(self):
        self.paper()
        for name in SEE_ALL:
            row, = self.find(name, "clients", client_id=ROWAN)
            self.assertEqual((row["product"], row["client_type"]), ("Investment Account", "Individual"), name)
            self.assertTrue(self.find(name, "papers", client_id=ROWAN), name)

    def test_others_see_the_name_the_contact_details_and_the_status(self):
        self.paper()
        for name in SEE_LITTLE:
            row, = self.find(name, "clients", client_id=ROWAN)
            self.assertEqual({key for key, value in row.items() if value is not None and not isinstance(value, possible.NotShown)} - {"email_changed_on", "phone_changed_on"},
                             {"client_id", "client_name", "status", "main_contact", "email", "phone", "prefers"}, name)
            person, = self.find(name, "people", client_id=ROWAN)
            self.assertEqual({key for key, value in person.items() if value is not None and not isinstance(value, possible.NotShown)} - {"address_changed_on"}, {"person_id", "client_id", "full_name", "address"}, name)
            for part in ("papers", "withdrawals", "ai_saves", "suggestions"):
                self.assertFalse([row for row in self._or_none(name, part) if row["client_id"] == ROWAN], (name, part))

    def _or_none(self, name, part):
        try:
            return self.find(name, part)
        except Hidden:
            return []

    def test_the_payments_manager_sees_nothing_of_a_possible_client(self):
        self.assertEqual(self.find("payments", "clients", client_id=ROWAN), [])
        self.assertEqual(len(self.find("payments", "clients")), 39)
        self.assertEqual(self.parts.records.find_clients(self.of("payments"), "Rowan"), [])
        self.assertIsNone(self.parts.records.named(self.of("payments"), "Rowan Ackerley"))

    def test_a_hidden_detail_cannot_be_searched_for(self):
        """Also "is empty" and "is not" say nothing about it."""
        for test, value in (("is", "Investment Account"), ("is not", "Personal Pension"), ("is empty", None), ("is not empty", None)):
            found = self.run_plan("service", "Client", ("Product", test, value))
            self.assertNotIn(ROWAN, {row["client_id"] for row in found.rows}, test)
        self.assertEqual(self.find("service", "clients", product="Investment Account", client_id=ROWAN), [])

    def run_plan(self, name, part, *filters, do="List", of=""):
        plan = search.read(part, {"filters": [{"field": field, "test": test, "value": value} for field, test, value in filters], "do": do, "of": of, "show": []}, self.parts.fields if hasattr(self.parts, "fields") else self.parts.records.fields)
        return search.run(plan, self.parts.records, self.of(name))

    def test_a_total_leaves_the_hidden_amount_out_and_says_nothing_wrong(self):
        with self.parts.database.change() as db:
            db.execute("UPDATE clients SET amount = 5000 WHERE client_id = ?", (ROWAN,))
        everyone, others = (self.run_plan(name, "Client", do="Add up", of="Amount (pounds)") for name in ("newbusiness", "service"))
        self.assertEqual(everyone.number - others.number, 5000)

    def test_the_words_of_the_client_are_not_shown_to_others(self):
        self.contact(**EMAIL)
        for name in SEE_LITTLE:
            row = next(row for row in self.find(name, "contacts", client_id=ROWAN) if row["contact_id"] == "H900")
            self.assertEqual(row["what_was_said"], say("possible_words"), name)
            self.assertNotIn("H900", {row["contact_id"] for row in self.run_plan(name, "Contact", ("What was said or sent", "contains", "bank statement")).rows})
        self.assertIn("bank statement", next(row for row in self.find("newbusiness", "contacts", client_id=ROWAN) if row["contact_id"] == "H900")["what_was_said"])

    def test_a_note_about_a_call_can_be_read_by_customer_services(self):
        self.contact(how="Phone", direction="From client", what_was_said="Rowan asked where the application is", reason="Other", written_by="Farah Linton")
        self.assertIn("Rowan asked", next(row for row in self.find("newjoiner", "contacts", client_id=ROWAN) if row["contact_id"] == "H900")["what_was_said"])

    def test_an_entry_of_new_business_is_not_shown_to_others(self):
        self.contact(how="Phone", direction="To client", what_was_said="Asked for proof of the inheritance", reason="Other", written_by="Gethin Rowe")
        self.assertEqual(next(row for row in self.find("service", "contacts", client_id=ROWAN) if row["contact_id"] == "H900")["what_was_said"], say("possible_words"))

    def test_the_team_leader_reads_the_words_when_somebody_may_be_in_danger(self):
        with self.parts.database.change() as db:
            item = db.execute("INSERT INTO added (name, reading) VALUES ('a.eml', ?)", (json.dumps({"note": {"danger": True}}),)).lastrowid
        self.contact(item=item, **EMAIL)
        said = {name: next(row for row in self.find(name, "contacts", client_id=ROWAN) if row["contact_id"] == "H900")["what_was_said"] for name in ("teamleader", "service")}
        self.assertEqual(said, {"teamleader": EMAIL["what_was_said"], "service": say("possible_words")})

    def test_a_task_of_new_business_is_not_shown_to_others(self):
        with self.parts.database.change() as db:
            self.parts.database.add_inside(db, "tasks", task_id="K900", client_id=ROWAN, what="Ask for the bank statement", owner="New Business", due="2027-01-05", status="Open")
        self.assertEqual([row["task_id"] for row in self.find("teamleader", "tasks", client_id=ROWAN)], [])
        self.assertEqual([row["task_id"] for row in self.find("newbusiness", "tasks", client_id=ROWAN)], ["K900"])

    def test_everything_shows_again_when_the_account_is_open_and_not_when_it_is_closed(self):
        self.status("Application closed")
        self.assertIsInstance(self.find("service", "clients", client_id=ROWAN)[0]["product"], possible.NotShown)
        self.status("Open")
        self.assertEqual(self.find("service", "clients", client_id=ROWAN)[0]["product"], "Investment Account")
        self.assertEqual(len(self.find("payments", "clients")), 40)

    def test_no_page_shows_a_hidden_detail(self):
        self.contact(**EMAIL)
        for name in ("service", "teamleader", "handler1", "headcompliance"):
            page = unescape(self.sign_in(name).get(f"/clients/{ROWAN}").text)
            self.assertNotIn("Investment Account", page, name)
            self.assertNotIn("bank statement", page, name)
            self.assertIn(say("possible_client"), page, name)
            self.assertNotIn("We hold no papers", page, name)


class OnThePages(PossibleTest):
    """S2."""
    def test_a_possible_client_is_not_in_the_list_or_a_view(self):
        for name in ("service", "newbusiness", "mlro"):
            page = self.sign_in(name).get("/clients").text
            self.assertNotIn(ROWAN, page, name)
            self.assertIn("39 clients", page, name)
            self.assertNotIn("Not open yet", page, name)

    def test_the_search_bar_finds_the_client_with_the_mark(self):
        for name in ("service", "newbusiness"):
            found = self.sign_in(name).get("/find", params={"words": "Rowan"}).text
            self.assertIn(ROWAN, found, name)
            self.assertIn(say("possible_client"), found, name)

    def test_a_search_in_the_list_leads_to_the_possible_client(self):
        page = self.sign_in("service").get("/clients", params={"find": "Rowan"}).text
        self.assertIn(f'href="/clients/{ROWAN}"', page)
        self.assertIn(say("possible_client"), page)

    def test_a_possible_client_has_no_adviser(self):
        self.assertEqual([row["client_id"] for row in self.parts.database.rows("clients") if not row["looked_after_by"]], [ROWAN])
        self.assertEqual(self.sign_in("teamleader").post(f"/clients/{ROWAN}/adviser", data={"adviser": "Farah Linton"}).status_code, 404)

    def test_a_count_of_clients_says_how_many_are_not_open_yet(self):
        plan = search.read("Client", {"filters": [], "do": "Count", "of": "", "show": []}, self.parts.records.fields)
        found = search.run(plan, self.parts.records, self.of("service"))
        self.assertEqual((found.number, found.beside), (40, say("possible_counted", count=1)))
        self.assertEqual(search.run(plan, self.parts.records, self.of("payments")).beside, "")

    def test_the_reports_leave_possible_clients_out(self):
        self.contact(how="Phone", direction="From client", what_was_said="A call", reason="Other", written_by="Farah Linton")
        before = self.sign_in("teamleader").get("/reports").text
        with self.parts.database.change() as db:
            db.execute("DELETE FROM contacts WHERE client_id = ?", (ROWAN,))
        self.assertEqual(before, self.sign_in("teamleader").get("/reports").text)

    def test_new_business_has_a_page_with_the_possible_clients(self):
        self.section.away = True  # the list of the CRM itself, while the part does not answer
        self.assertIn(ROWAN, self.sign_in("newbusiness").get("/new-clients").text)
        self.assertNotIn(ROWAN, self.sign_in("service").get("/new-clients").text)
        self.assertEqual(self.sign_in("payments").get("/new-clients").status_code, 404)


class InTheLink(PossibleTest):
    """S3."""
    def test_only_the_new_clients_part_gets_a_possible_client(self):
        self.paper()
        for status in possible.POSSIBLE:
            self.status(status)
            for tool in ("Core admin system", "Complaints agent", "AML agent"):
                for part in ("clients", "people"):
                    rows = self.parts.link.rows(tool, part)
                    self.assertFalse([row for row in rows if row["Client ID"] == ROWAN], (tool, part))
                    self.assertEqual(self.parts.link.rows(tool, part, ROWAN), [])
            self.assertTrue(self.parts.link.rows("Onboarding", "papers", ROWAN))
        self.status("Open")
        self.assertTrue(self.parts.link.rows("Core admin system", "clients", ROWAN))


IMOGEN = {"client_type": "Individual", "product": "Investment Account", "amount": "45,000", "email": "imogen@mail.example", "1|full_name": "Imogen Harcastle", "1|date_of_birth": "1981-06-02", "1|address": "4 Mill Lane, Leeds LS1 4AB", "1|country": "United Kingdom"}


class TypedInByHand(PossibleTest):
    """S4, PAG-02."""
    def type_in(self, name="newbusiness", **sent):
        return self.sign_in(name).post("/new-clients/new", data=IMOGEN | sent)

    def test_new_business_types_in_a_client_and_nobody_gets_a_task(self):
        page = self.type_in()
        client, = (row for row in self.parts.database.rows("clients") if row["client_name"] == "Imogen Harcastle")
        self.assertEqual((client["client_id"], client["status"], client["amount"], client["looked_after_by"], client["country"]), ("FW3001", "Not open yet", 45000, None, "United Kingdom"))
        self.assertTrue(str(page.url).endswith("/clients/FW3001"))
        self.assertEqual([row["full_name"] for row in self.parts.database.rows("people") if row["client_id"] == "FW3001"], ["Imogen Harcastle"])
        self.assertFalse([row for row in self.parts.database.rows("tasks") + self.parts.database.rows("papers") if row["client_id"] == "FW3001"])
        self.section.away = True
        self.assertIn("FW3001", self.sign_in("newbusiness").get("/new-clients").text)

    def test_nobody_else_can_open_or_send_the_form(self):
        for name in ("service", "teamleader", "mlro", "payments"):
            self.assertEqual((self.sign_in(name).get("/new-clients/new").status_code, self.type_in(name).status_code), (404, 404), name)

    def test_what_is_missing_or_impossible_is_said_and_nothing_is_saved(self):
        for sent, words in (({"1|full_name": ""}, "Full name"), ({"1|date_of_birth": ""}, "Date of birth of Imogen Harcastle: missing."), ({"product": ""}, "Product: missing."), ({"1|address": "Leeds"}, "postcode"),
                            ({"2|full_name": "Ada Harcastle", "client_type": "Joint clients"}, "Address of Ada Harcastle: missing."), ({"client_type": "Company", "client_name": "Harcastle Ltd", "product": "Personal Pension"}, "A company")):
            page = unescape(self.type_in(**sent).text)
            self.assertIn(words, page)
            self.assertIn("4 Mill Lane" if "1|address" not in sent else "Leeds", page)  # what was typed stays
        self.assertEqual(len(self.parts.database.rows("clients")), 40)

    def test_somebody_whom_we_may_know_is_asked_about_first(self):
        known = next(row for row in self.parts.database.rows("people") if row["client_id"] == "FW1002")
        sent = {"1|full_name": known["full_name"], "1|date_of_birth": known["date_of_birth"]}
        self.assertIn("This may be the same person as", self.type_in(**sent).text)
        self.assertEqual(len(self.parts.database.rows("clients")), 40)
        self.type_in(**sent, different="yes")
        self.assertEqual(len(self.parts.database.rows("clients")), 41)

    def test_a_joint_client_and_a_trust(self):
        self.type_in(**{"client_type": "Joint clients", "2|full_name": "Peter Harcastle", "2|date_of_birth": "1979-01-05", "2|address": "4 Mill Lane, Leeds LS1 4AB"})
        self.type_in(**{"client_type": "Trust", "client_name": "The Quill Trust", "1|full_name": "Ada Quill", "1|role": "Trustee"})
        self.assertEqual([row["client_name"] for row in self.parts.database.rows("clients")][-2:], ["Imogen and Peter Harcastle", "The Quill Trust"])

    def test_the_way_to_it_is_in_the_menu_add_on_every_page(self):
        """The page "New clients" itself comes from the part behind it."""
        for name, times in (("newbusiness", 1), ("headnewbusiness", 1), ("service", 0), ("teamleader", 0)):
            self.assertEqual(self.sign_in(name).get("/tasks").text.count('<a href="/new-clients/new">New client'), times, name)

    def test_it_can_be_undone(self):
        self.type_in()
        number = self.parts.intake.all()[0]["id"]
        browser = self.sign_in("newbusiness")
        self.assertEqual(browser.get(f"/added/{number}").status_code, 200)
        browser.post(f"/added/{number}/undo", data={"why": "Another reason"})
        self.assertEqual(len(self.parts.database.rows("clients")), 40)

    def test_the_link_does_not_give_the_client_to_another_tool(self):
        self.type_in()
        self.assertEqual(self.parts.link.rows("Core admin system", "clients", "FW3001"), [])


class WhoDecides(PossibleTest):
    """S5."""
    def second_change(self):
        for new in ({"phone": "07700 900555"}, {"email": "rowan.new@mail.example"}):
            self.sign_in("service").post(f"/clients/{ROWAN}/contact-details", data=new | {"way": "way_called"})

    def test_the_head_of_new_business_confirms_the_second_change(self):
        self.second_change()
        self.assertNotIn("rowan.new", self.sign_in("teamleader").get("/check").text)
        self.assertEqual(self.sign_in("teamleader").post("/changes/1", data={"decision": "confirm"}).status_code, 404)
        self.assertIn("rowan.new", self.sign_in("headnewbusiness").get("/check").text)
        self.sign_in("headnewbusiness").post("/changes/1", data={"decision": "confirm"})
        self.assertEqual(self.find("service", "clients", client_id=ROWAN)[0]["email"], "rowan.new@mail.example")

    def test_no_draft_for_a_possible_client(self):
        self.contact(**EMAIL)
        self.assertIn(say("possible_no_draft"), unescape(self.sign_in("newbusiness").post("/contacts/H900/reply").text))
        self.assertNotIn("/contacts/H900/reply", self.sign_in("newbusiness").get(f"/clients/{ROWAN}?part=activities").text)


if __name__ == "__main__":
    unittest.main()
