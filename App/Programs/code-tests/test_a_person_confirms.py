"""What a person confirms in version 1: every scan and photo, every sign of a complaint, and what the AI made of a note or an email (section 11, "After round 3")."""
import unittest
from datetime import date
from unittest import mock

from helpers import PROJECT, AppTest
from right_notes import NOTES, RightNotes, as_email
from right_papers import RightReader

from app import passing, rules, saving
from app.texts import say

WAITS = say("confirm_the_entry")


class _Notes(AppTest):
    def setUp(self):
        super().setUp()
        self.parts.asker.model.send = self.model = RightNotes()

    def note(self, number):
        browser = self.sign_in(NOTES[number]["Typed by"])
        answer = browser.post("/notes", data={"text": NOTES[number]["Text"], "client": NOTES[number]["Page open"] or ""})
        return browser, answer.text, self.parts.intake.all()[0]

    def email(self, number, who="service"):
        self.parts.intake.add(f"{number}.eml", as_email(number), who, "2027-01-04T09:00:00", str)
        self.parts.intake.read_next()
        return self.parts.intake.all()[0]

    def rows(self, part, item):
        return [row for row in self.parts.database.rows(part) if row["_item"] == item["id"]]

    @staticmethod
    def boxes(item):
        note = item["reading"]["note"]
        sent = {"client": item["reading"]["client"]["client"] or "", "kind": item["reading"]["type"], "original": "No", **{f"note|{key}": note[key] or "" for key in ("how", "direction", "reason", "what_was_said")}}
        for n, one in enumerate(note["tasks"]):
            sent |= {f"note|task|{n}|what": one["what"], f"note|task|{n}|due": one["due"] or ""}
        return sent | {"note|support": note["support"]}


class NotesTest(_Notes):
    def test_before_the_click_only_the_client_the_date_and_the_own_words_are_saved(self):
        _, page, item = self.note("N18")
        self.assertEqual((item["state"], item["failed"]), (saving.CHECK, [WAITS]))
        contact, = self.rows("contacts", item)
        self.assertEqual({key: contact[key] for key in ("client_id", "date", "what_was_said", "how", "direction", "reason", "call_back_promised_for", "written_by")},
                         {"client_id": NOTES["N18"]["Client"], "date": "2027-01-04", "what_was_said": " ".join(NOTES["N18"]["Text"].split()), "how": None, "direction": None, "reason": None, "call_back_promised_for": None, "written_by": "Farah Linton"})
        self.assertEqual(self.rows("tasks", item), [])
        self.assertEqual([row for row in self.parts.database.rows("ai_saves") if row["saved_on"].startswith("2027-01-04")], [])
        self.assertIn(WAITS, page)  # the person sees it at once
        self.assertIn("Confirm and save", page)

    def test_one_click_saves_the_entry_and_its_tasks_in_the_same_contact(self):
        browser, _, item = self.note("N18")
        before, = self.rows("contacts", item)
        browser.post(f"/added/{item['id']}/confirm", data=self.boxes(item))
        contact, = self.rows("contacts", item)
        self.assertEqual((contact["contact_id"], contact["what_was_said"], contact["reason"], contact["call_back_promised_for"]), (before["contact_id"], "Jess Marlowe wants to take 2,500 pounds out of her ISA. The form was sent.", NOTES["N18"]["Reason"], "2027-01-11"))
        self.assertEqual([row["due"] for row in self.rows("tasks", item)], ["2027-01-11"])
        self.assertEqual(self.parts.intake.get(item["id"])["state"], saving.CONFIRMED)

    def test_another_client_moves_what_was_kept(self):
        browser, _, item = self.note("N18")
        browser.post(f"/added/{item['id']}/confirm", data=self.boxes(item) | {"client": "FW1002"})
        self.assertEqual([row["client_id"] for part in ("contacts", "tasks") for row in self.rows(part, item)], ["FW1002", "FW1002"])

    def test_not_used_takes_the_kept_words_away(self):
        browser, _, item = self.note("N18")
        browser.post(f"/added/{item['id']}/not-used")
        self.assertEqual((self.rows("contacts", item), self.parts.intake.get(item["id"])["state"]), ([], saving.NOT_USED))

    def test_nothing_is_kept_when_saving_is_off(self):
        self.parts.saving.gate.switch(False, {"person": "Lena", "name": "teamleader", "job": "Customer Services team leader"}, "2027-01-04T09:00:00")
        _, _, item = self.note("N18")
        self.assertEqual((item["state"], self.rows("contacts", item)), (saving.CHECK, []))

    def test_the_task_to_reply_does_not_wait_and_comes_once(self):
        item = self.email("N12")
        self.assertEqual([(row["what"], row["due"], row["status"]) for row in self.rows("tasks", item)], [(say("task_reply", how="email"), "2027-01-05", "Open")])
        contact, = self.rows("contacts", item)
        self.assertIn(" ".join(NOTES["N12"]["Text"].split())[:60], contact["what_was_said"])
        self.assertNotIn("From:", contact["what_was_said"])
        self.sign_in("service").post(f"/added/{item['id']}/confirm", data=self.boxes(item) | {"note|task|0|due": "2027-01-06"})
        self.assertEqual([(row["what"], row["due"]) for row in self.rows("tasks", item)], [(say("task_reply", how="email"), "2027-01-06")])

    def test_a_reply_that_was_done_already_stays_done(self):
        item, browser = self.email("N12"), self.sign_in("service")
        task, = self.rows("tasks", item)
        self.sign_in("teamleader").post(f"/tasks/{task['task_id']}", data={"do": "done"})
        browser.post(f"/added/{item['id']}/confirm", data=self.boxes(item))
        self.assertEqual([row["status"] for row in self.rows("tasks", item)], ["Done"])

    def test_a_sign_of_danger_raises_the_alert_at_once(self):
        self.note("N07")
        self.assertIn(say("danger_for_leader").split(".")[0], self.sign_in("teamleader").get("/").text)

    def test_support_and_the_promised_call_back_are_suggestions_too(self):
        browser, page, item = self.note("N16")
        self.assertEqual([one for one in self.parts.support.waiting() if one["contact_id"] == self.rows("contacts", item)[0]["contact_id"]], [])
        self.assertIn("Contact by email only until April 2027", page)
        browser.post(f"/added/{item['id']}/confirm", data=self.boxes(item) | {"note|support": "Contact by email only"})
        self.assertIn("Contact by email only", [one["support"] for one in self.parts.support.waiting()])
        browser, page, item = self.note("N13")
        self.assertRegex(page, r'name="note\|called_back" value="yes" checked')
        browser.post(f"/added/{item['id']}/confirm", data=self.boxes(item))  # the tick was taken away
        self.assertFalse(self.parts.intake.get(item["id"])["reading"]["note"]["called_back"])

    def test_it_waits_at_the_top_for_the_writer_and_later_for_the_team_leader_too(self):
        _, _, item = self.note("N18")
        link = f'/added/{item["id"]}"'
        self.assertIn(link, self.sign_in("service").get("/check").text)
        self.assertNotIn(link, self.sign_in("teamleader").get("/check").text)
        with mock.patch.object(rules, "TODAY", date(2027, 1, 5)):
            self.assertNotIn(link, self.sign_in("teamleader").get("/check").text)
        with mock.patch.object(rules, "TODAY", date(2027, 1, 6)):
            self.assertIn(link, self.sign_in("teamleader").get("/check").text)

    def test_an_email_from_the_folder_waits_for_customer_services(self):
        item = self.email("N12", "incoming")
        for who, sees in (("teamleader", True), ("service", True), ("newbusiness", False)):
            self.assertEqual(f'/added/{item["id"]}"' in self.sign_in(who).get("/check").text, sees, who)

    def test_the_page_of_the_client_says_that_it_is_not_confirmed(self):
        browser, _, item = self.note("N18")
        self.assertIn(say("not_confirmed_note"), browser.get(f"/clients/{NOTES['N18']['Client']}").text)
        browser.post(f"/added/{item['id']}/confirm", data=self.boxes(item))
        self.assertNotIn(say("not_confirmed_note"), browser.get(f"/clients/{NOTES['N18']['Client']}").text)


class PictureTest(AppTest):
    def test_a_person_confirms_every_scan_and_a_pdf_with_text_is_still_saved_alone(self):
        for number, state, reason in (("P16", saving.CHECK, [say("picture_always_a_person")]), ("P01", saving.SAVED, [])):
            file = next((PROJECT / "tests" / "papers").glob(f"{number}.*"))
            self.parts.asker.model.send = RightReader(number)
            self.parts.intake.add(file.name, file.read_bytes(), "service", "2027-01-04T09:00:00", str, "No")
            self.parts.intake.read_next()
            item = self.parts.intake.all()[0]
            self.assertEqual((item["state"], item["failed"]), (state, reason), number)
        scan = self.parts.intake.all()[1]
        self.assertEqual([row for row in self.parts.database.rows("papers") if row["_item"] == scan["id"]], [])
        self.one_click(scan["id"], who="service")
        paper, = [row for row in self.parts.database.rows("papers") if row["_item"] == scan["id"]]
        self.assertEqual((paper["client_id"], paper["added_by"]), ("FW1004", "Farah Linton"))


class ComplaintTest(_Notes):
    def test_every_sign_goes_to_a_person_without_a_second_question(self):
        item = self.email("N05")
        self.assertFalse([body for body in self.model.sent if "about_us" in body["format"]["properties"]])
        self.assertEqual((item["state"], passing.asks(item), passing.unhappy(item), list(self.inbox.glob("*.eml"))), (saving.CHECK, True, False, []))
        self.assertIn(f'/added/{item["id"]}"', self.sign_in("teamleader").get("/check").text)  # the same day, so not only the person who added it

    def test_words_that_do_not_stand_there_are_asked_about_with_the_whole_text(self):
        self.parts.asker.model.send = RightNotes(N05={"complaint_words": "nobody wrote this"})
        item = self.email("N05")
        self.assertIn(" ".join(NOTES["N05"]["Text"].split())[:40], item["reading"]["note"]["complaint_doubt"])

    def test_after_yes_a_note_leads_to_the_page_that_passes_it_on(self):
        self.parts.asker.model.send = RightNotes(N01={"complaint": True, "complaint_words": " ".join(NOTES["N01"]["Text"].split()[:4])})
        browser, _, item = self.note("N01")
        page = browser.post(f"/added/{item['id']}/confirm", data=self.boxes(item) | {"note|complaint": "Yes"}).text
        self.assertIn("Pass it on to the complaints agent", page)

    def test_an_answered_email_is_passed_on_later_also_when_saving_is_off(self):
        item = self.email("N05")
        self.parts.passing.inbox = lambda: self.folder / "not there"
        self.sign_in("service").post(f"/added/{item['id']}/confirm", data=self.boxes(item) | {"note|complaint": "Yes"})
        self.parts.saving.gate.switch(False, {"person": "Lena", "name": "teamleader", "job": "Customer Services team leader"}, "2027-01-04T09:00:00")
        self.parts.passing.inbox = lambda: self.inbox
        self.parts.passing.again()
        self.assertEqual(len(list(self.inbox.glob("*.eml"))), 1)


if __name__ == "__main__":
    unittest.main()
