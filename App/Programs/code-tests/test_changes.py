"""A change of contact details is prepared, and a person confirms it. Also Undo."""
import re
import unittest
from email.message import EmailMessage
from html import unescape

from test_saving import SavingTest

from app.texts import say
from app import saving
from app.changes import WAYS

NEW_PHONE = "07700 900399"


class ChangeTest(SavingTest):
    def client(self, number):
        return self.rows("clients", client_id=number)[0]

    def change(self, client, who="service", way="way_called", **new):
        return self.sign_in(who).post(f"/clients/{client}/contact-details", data={"person": f"{client}-1", "way": way} | new)

    def phone_letter(self, **changes):
        """P26 is a letter from Nadia Fairclough (FW1018) with a new phone number."""
        return self.arrive("P26", **changes)


class ConfirmTest(ChangeTest):
    def test_a_letter_with_a_new_number_waits_and_shows_both_values(self):
        """CHG-01 and CHG-02."""
        old = self.client("FW1018")["phone"]
        number = self.phone_letter()
        self.assertEqual((self.item(number)["state"], self.client("FW1018")["phone"]), (saving.CHECK, old))
        page = unescape(self.sign_in("service").get(f"/added/{number}").text)
        self.assertIn(f"We hold now: {old}", page)
        self.assertIn("07700 900355", page)
        for words in ("I called the number we already hold", "The client is on the phone and passed the security questions", "Signed letter, with ID that we checked"):
            self.assertIn(words, page)
        self.assertEqual(len(re.findall(r'type="radio" name="way" value="\w+" required>', page)), 3)

    def test_a_request_without_a_choice_is_refused_and_recorded(self):
        """CHG-02 and check F16."""
        number, before = self.phone_letter(), self.client("FW1018")
        browser = self.sign_in("service")
        for extra in ({}, {"way": "because"}):
            page = browser.post(f"/added/{number}/confirm", data=self.boxes(browser, number) | extra).text
            self.assertIn("Choose how you know that the client asked for this.", page)
        page = self.change("FW1018", way="", address="1 Beacon Hill, Fernbridge, FB3 2QA").text
        self.assertIn("Choose how you know that the client asked for this.", page)
        self.assertEqual(self.client("FW1018"), before)
        log = self.parts.saving.log.all()
        self.assertEqual([(row["who"], row["what"], row["client_id"]) for row in log], [("Farah Linton", "Refused: a change of contact details", "FW1018")] * 3)

    def test_after_the_choice_the_number_changes_and_the_old_one_gets_the_message(self):
        """CHG-05."""
        old, number = self.client("FW1018")["phone"], self.phone_letter()
        browser = self.sign_in("service")
        browser.post(f"/added/{number}/confirm", data=self.boxes(browser, number) | {"way": "way_signed_letter"})
        self.assertEqual(self.client("FW1018")["phone"], "07700 900355")
        change = self.rows("changes")[0]
        self.assertEqual((change["change_id"], change["field"], change["old_value"], change["new_value"], change["changed_by"], change["changed_on"], change["reason"], change["paper_id"]),
                         ("V001", "Phone number", old, "07700 900355", "Farah Linton", "2027-01-04", "Signed letter, with ID that we checked", "D3001"))
        with self.parts.database.change() as db:
            sent = [dict(row) for row in db.execute("SELECT send_to, words FROM outbox")]
        self.assertEqual(sent, [{"send_to": old, "words": "Your contact details were changed. If you did not ask for this, call us."}])
        self.assertIn(f"Text message to {old}", browser.get("/clients/FW1018").text)
        self.assertEqual(self.rows("suggestions", detail="New phone number")[0]["job"], "CRM-2")

    def test_an_email_from_an_unknown_address_needs_a_call(self):
        """CHG-03 and check F14."""
        def mail(sender):
            message = EmailMessage()
            message["From"], message["Subject"], message["Date"] = f"Somebody <{sender}>", "New number", "Mon, 04 Jan 2027 08:00:00 +0000"
            message.set_content(f"Hello, my new phone number is {NEW_PHONE}. {sender}")
            return message.as_bytes()

        def for_harriet(reading):
            reading["client"] = {"client": "FW1001", "person": "FW1001-1", "agreed": [], "differences": []}
            for one in reading["values"]:
                one["value"] = {"full_name": "Harriet Colwell", "new_phone": NEW_PHONE}.get(one["key"], one["value"])
        browser = self.sign_in("service")
        unknown = self.phone_letter(name="a.eml", data=mail("harriet@other.example"), change=for_harriet)
        page = unescape(browser.get(f"/added/{unknown}").text)
        self.assertEqual(re.findall(r'name="way" value="(\w+)" required disabled', page), ["way_on_the_phone", "way_signed_letter"])
        for way in WAYS[1:]:
            self.assertIn("Call the number we already hold first", browser.post(f"/added/{unknown}/confirm", data=self.boxes(browser, unknown) | {"way": way}).text)
        self.assertNotEqual(self.client("FW1001")["phone"], NEW_PHONE)
        browser.post(f"/added/{unknown}/confirm", data=self.boxes(browser, unknown) | {"way": "way_called"})
        self.assertEqual(self.client("FW1001")["phone"], NEW_PHONE)
        known = self.phone_letter(name="b.eml", data=mail(self.client("FW1001")["email"]), change=for_harriet)
        self.assertNotIn("disabled", browser.get(f"/added/{known}").text)

    def test_a_change_by_hand_checks_the_value(self):
        self.assertIn("is not a possible phone number", self.change("FW1002", phone="0770").text)
        self.assertIn("no possible postcode", self.change("FW1002", address="Somewhere").text)
        self.assertIn("This is what we hold already: Phone number.", self.change("FW1002", phone=self.client("FW1002")["phone"]).text)
        self.assertIn("There is no new address", self.change("FW1002").text)
        self.change("FW1002", address="1 Beacon Hill, Fernbridge, FB3 2QA")
        self.assertEqual(self.rows("people", person_id="FW1002-1")[0]["address"], "1 Beacon Hill, Fernbridge, FB3 2QA")

    def test_who_may_not_change_contact_details(self):
        for name in ("complaints", "headcompliance", "payments", "analyst"):
            if name in self.names():
                self.assertEqual(self.change("FW1002", who=name, phone=NEW_PHONE).status_code, 404, name)
        self.assertEqual(self.rows("changes"), [])

    def names(self):
        return [row[0] for row in self.parts.staff_list]


class SecondChangeTest(ChangeTest):
    """CHG-04 and check F15."""
    def setUp(self):
        super().setUp()
        self.parts.database.add("changes", change_id="V001", client_id="FW1005", field="Phone number", old_value="1", new_value="2", changed_by="Farah Linton", changed_on="2026-12-30", reason="x")

    def test_the_second_one_waits_for_the_team_leader(self):
        old = self.client("FW1005")["email"]
        self.change("FW1005", email="new@mail.example")
        self.assertEqual(self.client("FW1005")["email"], old)
        self.assertEqual(self.sign_in("clientcare").post("/changes/1", data={"decision": "confirm"}).status_code, 404)
        leader = self.sign_in("teamleader")
        page = leader.get("/check").text
        self.assertIn("The team leader must confirm it", page)
        self.assertIn("new@mail.example", page)
        leader.post("/changes/1", data={"decision": "confirm"})
        self.assertEqual(self.client("FW1005")["email"], "new@mail.example")
        self.assertEqual(self.rows("changes")[-1]["changed_by"], "Farah Linton, confirmed by Maren Holloway")
        self.assertIn("This was already done", leader.post("/changes/1", data={"decision": "no"}).text)

    def test_the_same_detail_again_or_an_old_change_does_not_wait(self):
        self.change("FW1005", phone=NEW_PHONE)
        self.assertEqual(self.client("FW1005")["phone"], NEW_PHONE)
        self.parts.database.add("changes", change_id="V009", client_id="FW1002", field="Phone number", old_value="1", new_value="2", changed_by="x", changed_on="2026-12-04", reason="x")
        self.change("FW1002", email="new@mail.example")
        self.assertEqual(self.client("FW1002")["email"], "new@mail.example")

    def test_a_letter_that_changes_a_second_detail(self):
        self.parts.database.add("changes", change_id="V002", client_id="FW1018", field="Email address", old_value="1", new_value="2", changed_by="x", changed_on="2026-12-20", reason="x")
        number, browser = self.phone_letter(), self.sign_in("service")
        browser.post(f"/added/{number}/confirm", data=self.boxes(browser, number) | {"way": "way_called"})
        self.assertEqual(self.item(number)["state"], saving.WITH_LEADER)
        self.assertNotEqual(self.client("FW1018")["phone"], "07700 900355")
        self.sign_in("teamleader").post("/changes/1", data={"decision": "confirm"})
        self.assertEqual((self.client("FW1018")["phone"], self.item(number)["state"], self.rows("changes")[-1]["paper_id"]), ("07700 900355", saving.CONFIRMED, "D3001"))


class UndoTest(ChangeTest):
    """CHG-06."""
    def test_a_new_client_and_everything_with_it_is_gone_from_the_pages(self):
        number = self.arrive("P01")
        service = self.sign_in("service")
        self.assertIn(f'action="/added/{number}/undo"', service.get(f"/added/{number}").text)
        self.assertEqual(self.sign_in("clientcare").post(f"/added/{number}/undo", data={"why": "Another reason"}).status_code, 404)
        service.post(f"/added/{number}/undo", data={"why": "Another reason"})
        self.assertEqual(service.get("/clients/FW3001").status_code, 404)
        self.assertNotIn("Imogen", service.get("/clients").text)
        self.assertEqual((len(self.rows("clients")), len(self.rows("tasks")), len(self.rows("papers", client_id="FW3001"))), (40, 0, 0))
        self.assertRegex(self.rows("ai_saves")[0]["undone"], r"^By Farah Linton on 4 January 2027")
        self.assertIn("Undo", [line["what"] for line in self.parts.saving.log.all()])
        with self.parts.database.change() as db:
            self.assertEqual(db.execute("SELECT client_name FROM clients WHERE client_id = 'FW3001'").fetchone()[0], "Imogen Harcastle")  # hidden, and not deleted
        self.assertIn("This was already done", service.post(f"/added/{number}/undo", data={"why": "Another reason"}).text)
        self.arrive("P01")  # the same file can be added again
        self.assertEqual(self.rows("clients")[-1]["client_id"], "FW3002")

    def test_undo_asks_why_and_keeps_the_choice(self):
        """CHG-14 and F47."""
        number = self.arrive("P16")
        leader = self.sign_in("teamleader")
        for why in ("", "I did not like it", "The AI was wrong"):
            self.assertIn(say("undo_reason_needed"), leader.post(f"/added/{number}/undo", data={"why": why}).text)
        self.assertEqual((self.item(number)["state"], self.rows("ai_saves")[0]["undone"]), (saving.SAVED, "No"))
        self.assertIn("<option>The AI was wrong: Wrong client</option>", leader.get("/by-ai").text)
        leader.post(f"/added/{number}/undo", data={"why": "The AI was wrong: Wrong client"})
        self.assertRegex(self.rows("ai_saves")[0]["undone"], r"The AI was wrong: Wrong client$")
        self.assertEqual(self.item(number)["state"], saving.UNDONE)

    def test_the_team_leader_can_undo_too(self):
        number, leader = self.arrive("P12"), self.sign_in("teamleader")
        self.assertIn(f'action="/added/{number}/undo"', leader.get("/by-ai").text)
        leader.post(f"/added/{number}/undo", data={"why": "Another reason"})
        self.assertEqual(self.rows("papers", paper_id="D3001"), [])
        self.assertIn("By Maren Holloway", leader.get("/by-ai").text)

    def test_no_undo_after_somebody_worked_on_the_client(self):
        number = self.arrive("P01")
        self.change("FW3001", phone=NEW_PHONE)
        page = self.sign_in("service").post(f"/added/{number}/undo", data={"why": "Another reason"}).text
        self.assertIn("Somebody has worked on this client since", page)
        self.assertEqual(len(self.rows("clients")), 41)


if __name__ == "__main__":
    unittest.main()
