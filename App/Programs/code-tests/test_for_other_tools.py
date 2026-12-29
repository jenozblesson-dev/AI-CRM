"""What the client portal, onboarding and core admin need from the CRM: ADD-18, ADD-19, CHG-13, NOT-13 and RUN-14."""
import json
import re
import unittest
from html import unescape

from helpers import PretendModel
from right_plans import plan
from test_changes import ChangeTest
from test_saving import PAPERS

from app import access, changes, fields, saving, search
from app.texts import say

POST = "original_by_post"


class PaperTest(ChangeTest):
    def add(self, name="P12.jpg", who="service", **sent):
        file = next(PAPERS.glob("P12.*")) if name == "P12.jpg" else None
        return self.sign_in(who).post("/add", files={"file": (name, file.read_bytes() if file else b"From: a@mail.example\nSubject: Hello\n\nHello, a question.")}, data=sent)

    def test_only_photo_id_and_proof_of_address_are_asked_for_on_the_portal(self):
        """ADD-18."""
        listed = fields.load()
        self.assertEqual({kind for kind, mark in listed.ask_on_portal.items() if mark == "yes"}, {"Passport", "Driving licence", "Proof of address"})
        self.assertEqual(set(listed.ask_on_portal), set(listed.parts["papers"].fields["type"].choices))

    def test_the_person_who_adds_a_paper_must_choose_and_nothing_is_set_before(self):
        """ADD-19."""
        browser = self.sign_in("service")
        form = re.search(r'<form method="post" action="/add".*?</form>', browser.get("/").text, re.S)[0]
        self.assertNotIn("checked", form)
        self.assertIn(say("original_needed"), unescape(self.add().text))
        self.assertIn(say("original_needed"), unescape(self.add(original="Not recorded").text))
        self.assertEqual(self.parts.intake.all(), [])
        self.add(original="Yes")
        self.assertEqual(self.parts.intake.all()[0]["original"], "Yes")

    def test_an_email_is_never_an_original_by_post(self):
        self.add("a.eml", original="Yes")
        self.add("b.eml", who="newjoiner")
        self.assertEqual({item["original"] for item in self.parts.intake.all()}, {"No"})

    def test_the_choice_is_kept_with_the_paper(self):
        self.arrive("P12", original="Yes")
        self.assertEqual([row[POST] for row in self.rows("papers", added_on="2027-01-04")], ["Yes"])

    def test_an_old_paper_or_an_unknown_way_in_is_not_recorded_and_never_no(self):
        self.assertEqual({row[POST] for row in self.rows("papers")}, {"Not recorded"})
        self.arrive("P12", original=None)
        self.assertEqual([row[POST] for row in self.rows("papers", added_on="2027-01-04")], ["Not recorded"])

    def test_who_confirms_must_choose_when_nobody_did(self):
        number, browser = self.phone_letter(original=None), self.sign_in("service")
        sent = self.boxes(browser, number) | {"way": "way_called"}
        self.assertIn(say("original_needed"), unescape(browser.post(f"/added/{number}/confirm", data=sent).text))
        browser.post(f"/added/{number}/confirm", data=sent | {"original": "Yes"})
        self.assertEqual(self.item(number)["state"], saving.CONFIRMED)
        self.assertEqual([row[POST] for row in self.rows("papers", added_on="2027-01-04")], ["Yes"])

    def test_the_ai_is_never_asked(self):
        code = "".join((PAPERS.parent.parent / "app" / name).read_text(encoding="utf-8") for name in ("reading.py", "papers.py", "notes.py")).lower()
        for word in ("original", "envelope", "stamp"):
            self.assertNotIn(word, code)

    def test_a_correction_keeps_the_old_value(self):
        paper = self.rows("papers", client_id="FW1001")[0]["paper_id"]
        for who, status in (("payments", 404), ("analyst", 403), ("newbusiness", 200), ("headnewbusiness", 200), ("service", 200)):
            self.assertEqual(self.sign_in(who).post(f"/papers/{paper}/original", data={"original": "Yes"}).status_code, status, who)
        self.sign_in("service").post(f"/papers/{paper}/original", data={"original": "No"})
        self.sign_in("service").post(f"/papers/{paper}/original", data={"original": "Not recorded"})
        self.assertEqual([(row["field"], row["old_value"], row["new_value"], row["paper_id"]) for row in self.rows("changes")],
                         [("Original sent by post", "Not recorded", "Yes", paper), ("Original sent by post", "Yes", "No", paper)])
        self.assertEqual(self.rows("papers", paper_id=paper)[0][POST], "No")

    def test_a_paper_that_may_not_be_opened_cannot_be_corrected(self):
        paper = self.rows("papers", type="Source of wealth evidence")[0]
        self.assertEqual(self.sign_in("service").post(f"/papers/{paper['paper_id']}/original", data={"original": "Yes"}).status_code, 404)
        self.sign_in("newbusiness").post(f"/papers/{paper['paper_id']}/original", data={"original": "Yes"})
        self.assertEqual(self.parts.records.row_group("changes", self.rows("changes")[0]), "F")


class HiddenPaperTest(ChangeTest):
    def test_the_mark_never_shows_that_a_hidden_paper_exists(self):
        """ADD-19: the mark has the group of its paper. A source of wealth paper and an application form are hidden with it, on the page, in the Ask box and in its table."""
        question = "Which original papers were sent by post?"
        wealth = next(row for row in self.rows("papers") if row["type"] == "Source of wealth evidence")
        client = wealth["client_id"]
        self.parts.database.add("papers", paper_id="D9001", client_id=client, type="Application form", file=wealth["file"], original_by_post="Not recorded")
        hidden = [wealth, *self.rows("papers", paper_id="D9001")]
        shown = next(row for row in self.rows("papers", client_id=client) if row["type"] not in ("Source of wealth evidence", "Application form"))
        for row in (*hidden, shown):
            self.sign_in("newbusiness").post(f"/papers/{row['paper_id']}/original", data={"original": "Yes"})
        self.parts.asker.model.send = PretendModel({question: plan("Paper", ("Original sent by post", "is", "Yes"))}, sentence="These are the papers.")
        for who, sees in (("service", False), ("teamleader", False), ("clientcare", False), ("handler1", False), ("newbusiness", True)):
            browser = self.sign_in(who)
            answer, page = self.ask_and_search(browser, question).text, browser.get(f"/clients/{client}").text
            sees_others = "E" in access.of(self.parts.staff.get(who)).groups  # the complaints team opens no paper at all
            self.assertEqual(shown["paper_id"] in answer, sees_others, who)
            self.assertEqual(f"/papers/{shown['paper_id']}" in page, sees_others, who)
            for row in hidden:
                self.assertEqual(row["paper_id"] in answer, sees, who)
                self.assertEqual(browser.get(f"/records/papers/{row['paper_id']}").status_code, 200 if sees else 404, who)
            self.assertEqual(hidden[0]["paper_id"] in page, sees, who)
            told = [row for row in self.parts.records.find("changes", access.of(self.parts.staff.get(who))) if row["paper_id"] in {one["paper_id"] for one in hidden}]
            self.assertEqual(bool(told), sees, who)

    def test_a_count_leaves_a_hidden_paper_out(self):
        """F46."""
        question = "How many original papers were sent by post?"
        with self.parts.database.change() as db:
            db.execute("UPDATE papers SET original_by_post = 'Yes' WHERE paper_id IN (SELECT paper_id FROM papers WHERE type = 'Source of wealth evidence' LIMIT 1) OR paper_id IN (SELECT paper_id FROM papers WHERE type = 'Passport' LIMIT 2)")
        wanted = search.read(*plan("Paper", ("Original sent by post", "is", "Yes"), do="Count"), self.parts.database.fields)
        for job, count in (("Customer Services adviser", 2), ("New Business adviser", 3)):
            self.assertEqual(search.run(wanted, self.parts.records, access.of({"job": job})).number, count, question)

    def test_a_hidden_file_counts_as_not_there(self):
        paper = next(row for row in self.rows("papers") if row["type"] == "Source of wealth evidence")
        wanted = search.read(*plan("Paper", ("File", "is", paper["file"])), self.parts.database.fields)
        for job, there in (("Customer Services adviser", False), ("New Business adviser", True)):
            self.assertEqual(search.unknown_value(wanted, self.parts.records, access.of({"job": job})) is None, there, job)


class LastChangeTest(ChangeTest):
    def test_the_day_of_the_last_change_of_each_detail(self):
        """CHG-13."""
        day = lambda: [self.client("FW1009")[key] for key in ("phone_changed_on", "email_changed_on")] + [self.rows("people", person_id="FW1009-1")[0]["address_changed_on"]]  # noqa: E731
        self.assertEqual(day(), [None, None, "2026-10-06"])  # the address change that was copied at the start
        self.change("FW1009", phone="07700 900777")
        self.assertEqual(day(), ["2027-01-04", None, "2026-10-06"])


class ListsTest(ChangeTest):
    def test_a_new_entry_of_a_list_needs_no_code(self):
        """RUN-14. "Portal" stands in a changed copy of the data file."""
        listed = json.loads(fields.FILE.read_text(encoding="utf-8"))
        part = next(one for one in listed["parts"] if one["key"] == "contacts")
        next(one for one in part["fields"] if one["key"] == "how")["choices"].append("Portal")
        listed["confirmed_by"].append({"words": "way_signed_letter", "for_unknown_sender": "yes"})
        file = self.folder / "fields.json"
        file.write_text(json.dumps(listed), encoding="utf-8")
        changed = fields.load(file)
        self.parts.database.fields.parts["contacts"] = changed.parts["contacts"]
        browser = self.sign_in("service")
        self.assertIn("<option>Portal</option>", browser.get("/contacts/new").text)
        browser.post("/contacts", data={"client": "FW1017", "date": "2027-01-04", "how": "Portal", "direction": "From client", "reason": "Other", "what_was_said": "Asked a question."})
        self.assertEqual(self.rows("contacts")[-1]["how"], "Portal")
        self.assertEqual(changes.ways_of(changed), (("way_called", "way_on_the_phone", "way_signed_letter", "way_signed_letter"), ("way_called", "way_signed_letter")))

    def test_the_message_for_the_client_is_a_field_of_its_own(self):
        """NOT-13."""
        self.assertEqual({row["for_client"] for row in self.rows("contacts")}, {None})
        self.sign_in("service").post("/contacts", data={"client": "FW1017", "date": "2027-01-04", "how": "Secure message", "direction": "To client", "reason": "Other", "what_was_said": "Sent the opening hours.", "for_client": "We are open from 9 to 5."})
        self.assertEqual([(row["what_was_said"], row["for_client"]) for row in self.rows("contacts")[-1:]], [("Sent the opening hours.", "We are open from 9 to 5.")])


if __name__ == "__main__":
    unittest.main()
