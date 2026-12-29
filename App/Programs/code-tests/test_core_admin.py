"""The two links between the CRM and core admin: what it reads about our clients, and its news for their history."""
import json
import unittest

from helpers import AppTest, PretendNeighbour

from app import updates

KEY, NAME = "made-new-for-this-test", "FERNHAVEN_CRM_KEY_CORE_ADMIN_SYSTEM"
CLIENT, JOINT = "FW1001", "FW1018"
FIELDS = {"client_id", "client_name", "client_type", "product", "main_contact", "email", "email_changed_on", "email_before", "phone", "phone_changed_on", "phone_before", "letters_paused_until", "open_complaint", "people", "support_notes", "permissions"}


class CoreAdminTest(AppTest):
    def setUp(self):
        super().setUp()
        self.set_up()
        self.parts.link.keys[NAME] = KEY
        self.open = [{"client_id": JOINT, "open": "Yes"}, {"client_id": CLIENT, "open": "No"}]
        self.parts.records.others.neighbours["complaints"] = PretendNeighbour(lambda **_: self.open)
        self.link = self.parts.core_admin
        self.link.refresh()

    def ask(self, key=KEY):
        return self.browser().get("/link/core-admin", headers={"Authorization": f"Bearer {key}"})

    def clients(self):
        return {one["client_id"]: one for one in self.ask().json()["clients"]}


class WhatItReads(CoreAdminTest):
    def test_every_open_client_with_exactly_the_agreed_fields(self):
        found = self.clients()
        self.assertEqual(len(found), 39)
        self.assertNotIn("FW1016", found)
        self.assertTrue(all(set(one) == FIELDS for one in found.values()))
        self.assertEqual([set(one) for one in found[JOINT]["people"]], [{"person_id", "role", "full_name", "date_of_birth"}] * 2)
        self.assertNotRegex(self.ask().text, r"(?i)rating|screening|wealth|\bhold\b|expiry|task")

    def test_only_with_the_key_of_core_admin(self):
        self.assertEqual(self.ask("wrong").status_code, 401)
        self.parts.link.keys["FERNHAVEN_CRM_KEY_CLIENT_PORTAL"] = "another"
        self.assertEqual(self.ask("another").status_code, 403)

    def test_an_open_complaint_counts_also_one_that_still_waits_here(self):
        found = self.clients()
        self.assertEqual((found[JOINT]["open_complaint"], found[CLIENT]["open_complaint"]), (True, False))
        self.inbox.rmdir()
        portal = self.parts.portal
        (portal.inbox / "a.json").write_text(json.dumps({"kind": "message", "client": CLIENT, "at": "2027-01-04T09:00:00", "words": "You lost my form.", "about": "Complaint", "to": ["complaints"], "item": "1"}), encoding="utf-8")
        portal.take_all()
        self.assertTrue(self.clients()[CLIENT]["open_complaint"])

    def test_without_a_fresh_answer_of_the_complaints_agent_there_is_none(self):
        self.now += 60
        self.assertEqual(self.ask().status_code, 200)
        self.parts.records.others.neighbours["complaints"] = PretendNeighbour()
        self.link.refresh()
        self.assertEqual(self.ask().status_code, 200)
        self.now += 600
        self.assertEqual(self.ask().status_code, 503)
        self.assertNotIn("open_complaint", self.ask().text)

    def test_nothing_is_said_before_the_first_answer(self):
        self.link.asked_at = None
        self.assertEqual(self.ask().status_code, 503)

    def test_the_old_address_stands_beside_the_new_one(self):
        before = self.clients()[CLIENT]
        self.assertEqual((before["email_before"], before["phone_before"], before["letters_paused_until"]), (None, None, None))
        account = {"name": "service", "person": "Farah Linton", "job": "Customer Services adviser"}
        self.assertIsNone(self.parts.saving.change_by_hand(CLIENT, f"{CLIENT}-1", {"email": "new@mail.example"}, "way_called", account))
        after = self.clients()[CLIENT]
        self.assertEqual((after["email"], after["email_before"], after["email_changed_on"]), ("new@mail.example", before["email"], "2027-01-04"))

    def test_support_and_permissions_say_if_a_person_confirmed_them(self):
        waiting = {one["client_id"] for one in self.parts.support.waiting()}
        self.assertTrue(waiting)
        found = self.clients()
        for client in waiting & set(found):
            self.assertIn(False, [one["confirmed"] for one in found[client]["support_notes"]])
        self.parts.database.add("support_notes", note_id="S001", client_id=CLIENT, support="Large print", agreed_on="2027-01-04", next_check="2028-01-04")
        self.parts.database.add("permissions", permission_id="R001", client_id=CLIENT, person="Tom Colwell", kind="Power of attorney", checked_on="2027-01-04", checked_by="Sadie Holm")
        reading = {"type": "Permission form", "client": {"client": CLIENT}, "values": [{"key": "may_speak", "value": "Ada Colwell", "person": None, "second": None}]}
        with self.parts.database.change() as db:
            db.execute("INSERT INTO added (name, who, added_at, state, reading) VALUES ('form.pdf', 'service', '2027-01-04T09:00:00', 'Please check', ?)", (json.dumps(reading),))
        found = self.clients()[CLIENT]
        self.assertIn({"what_we_do": "Large print", "confirmed": True}, found["support_notes"])
        self.assertEqual(found["permissions"], [{"full_name": "Tom Colwell", "kind": "Power of attorney", "confirmed": True}, {"full_name": "Ada Colwell", "kind": "Signed permission form", "confirmed": False}])


class ItsNews(CoreAdminTest):
    def line(self, number, text, reference="W023"):
        return {"number": number, "client": CLIENT, "reference": reference, "day": "2027-01-04", "update": text}

    def take(self, *lines):
        self.parts.updates.keys = {updates.CORE_ADMIN: KEY}
        self.parts.updates._ask = lambda tool, last: [one for one in lines if one["number"] > last]
        self.parts.updates.read_all()

    def test_its_seven_texts_stand_in_the_history(self):
        texts = ("Account opened", "Account taken back", "Payment received", "Withdrawal requested", "Payment sent", "Payment came back", "Payment refused by the bank")
        self.take(*(self.line(n, text, "AC1001-1" if n < 4 else "W023") for n, text in enumerate(texts, 1)))
        self.assertEqual({one["words"] for one in self.parts.updates.of(CLIENT)}, set(texts))
        page = self.sign_in("service").get(f"/clients/{CLIENT}?part=activities").text
        self.assertIn("Payment came back", page)
        self.assertIn("From core admin", page)

    def test_a_text_or_a_reference_outside_the_list_is_refused(self):
        for wrong in (self.line(1, "Payment on hold"), self.line(1, "Payment sent", "500 pounds")):
            with self.assertLogs(level="WARNING"):
                self.take(wrong)
        self.assertEqual(self.parts.updates.of(CLIENT), [])

    def test_only_who_sees_payments_sees_them(self):
        self.take(self.line(1, "Payment sent"))
        for name, sees in (("service", True), ("payments", True), ("handler1", True), ("marketing", False)):
            page = self.sign_in(name).get(f"/clients/{CLIENT}?part=activities").text
            self.assertEqual((name, "Payment sent" in page), (name, sees))


if __name__ == "__main__":
    unittest.main()
