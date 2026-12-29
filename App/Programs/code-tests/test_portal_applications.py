"""An application that somebody without a client number sends through the portal. Nobody becomes a client before a person has confirmed the form."""
import json
import secrets
import unittest

from test_portal import AT, KEY, PortalTest, pdf, photo

NUMBER, NEW = "P48201733", "FW3001"
DANA = {"full_name": "Dana Okoro", "date_of_birth": "1988-05-14", "address": "9 Harbour Row, Stonewick, SV2 6QT", "country": "United Kingdom", "nationality": "British", "job": "Nurse", "role": "Client"}
FORM = {"client_name": "Dana Okoro", "client_type": "Individual", "product": "Stocks and Shares ISA", "country": "United Kingdom", "amount": "12,000", "main_contact": "Dana Okoro", "email": "dana@example.com",
        "phone": "07700 900501", "prefers": "Email", "how_met": "Remote", "source_of_wealth": "Savings from my work."}
FIVE = {"Received", "We need something from you", "Being checked", "Open. You can register now", "Closed"}


class ApplicationTest(PortalTest):
    def paper_beside(self, type="Photo ID", data=None, **more):
        file = f"{secrets.token_hex(16)}.png"
        (self.portal.papers / file).write_bytes(data or photo())
        (self.portal.papers / f"{file}.json").write_text(json.dumps({"client": None, "for": "application", "at": AT, "name": "My paper", "file": file, "type": type} | more), encoding="utf-8")
        self.portal.take_all()
        return file

    def apply(self, *papers, number=NUMBER, **more):
        form = f"{secrets.token_hex(16)}.pdf"
        (self.portal.papers / form).write_bytes(pdf())
        self.send("application", None, application=number, form=form, papers=[{"file": file, "type": kind, "person": "Dana Okoro"} for file, kind in papers], **more)
        return next((one for one in self.parts.intake.all() if one["name"] == f"Application {number}.pdf"), None)

    def read_as(self, item, kind, values, people=(), picture=False):
        """The paper as the reader gives it. Then the CRM decides what happens with it."""
        def line(key, value, person=None):
            return {"key": key, "name": key.replace("_", " ").capitalize(), "value": value, "person": person, "second": None, "place": ""}
        reading = {"type": kind, "type_by_rule": kind, "is_picture": picture, "client": {"client": None, "person": None, "several": []}, "order": "", "bank_details": False, "note": None,
                   "values": [line(*one) for one in values.items()] + [line(key, value, one["full_name"]) for one in people for key, value in one.items()]}
        self.parts.intake.update(item["id"], state="Read", reading=json.dumps(reading))
        self.parts.intake.finish(item["id"])
        return self.item(item)

    def item(self, item):
        return self.parts.intake.get(item["id"])

    def waits(self, name="My paper.png"):
        return next(one for one in self.parts.intake.all() if one["name"] == name and one["state"] == "Waiting")

    def read_form(self, item, people=(DANA,), **more):
        return self.read_as(item, "Application form", FORM | more, people)

    def confirmed(self, item):
        """New Business presses the button, and the portal's files are looked at again."""
        page = self.one_click(item["id"], "newbusiness")
        self.portal.take_all()
        return page

    def status(self, number=NUMBER, key=KEY):
        self.parts.link.keys["FERNHAVEN_CRM_KEY_CLIENT_PORTAL"] = KEY
        return self.browser().get(f"/link/application-status/{number}", headers={"Authorization": f"Bearer {key}"})

    def stage(self, words, missing=()):
        """What everybody outside New Business reads."""
        self.section.answers["clients"] = {"clients": [{"client_id": NEW, "application_id": "AP-0002", "status": words, "missing": None if missing is None else list(missing), "can_be_undone": False}]}


class TheForm(ApplicationTest):
    def test_nobody_becomes_a_client_before_a_person_confirmed_it(self):
        """The form is a PDF with real text and everything on it fits, and still a person looks. Anybody can fill it in without a sign-in."""
        item = self.read_form(self.apply())
        self.assertEqual((item["state"], self.rows("clients", NEW)), ("Please check", []))
        self.assertIn(NUMBER, " ".join(item["failed"]))
        self.assertIn(NUMBER, self.sign_in("newbusiness").get(f"/added/{item['id']}").text)
        self.confirmed(item)
        self.assertEqual((self.item(item)["state"], self.rows("clients", NEW)[0]["status"]), ("Confirmed by a person", "Not open yet"))

    def test_the_same_application_comes_in_once(self):
        self.apply()
        self.apply()
        self.assertEqual(len(self.parts.intake.all()), 1)

    def test_what_is_not_in_the_agreed_form_is_set_aside(self):
        for more in ({"application": "FW1001"}, {"application": ""}, {"papers": "all"}, {"papers": [{"file": "../crm.sqlite"}]}, {"form": "nothing.pdf"}, {"form": "../../crm.sqlite"}):
            with self.subTest(more=more):
                form = f"{secrets.token_hex(16)}.pdf"
                (self.portal.papers / form).write_bytes(pdf())
                self.send("application", None, **({"application": NUMBER, "form": form, "papers": []} | more))
                self.assertEqual(self.parts.intake.all(), [])
        self.assertEqual(self.status().status_code, 404)

    def test_no_other_item_comes_without_a_client(self):
        self.send("message", None, words="Hello", about="Question", to=["service"], item="a1")
        self.assertEqual(len(list((self.portal.inbox / "not taken").iterdir())), 1)


class ThePapers(ApplicationTest):
    def setUp(self):
        super().setUp()
        self.photo_id = self.paper_beside()
        self.values = {"full_name": DANA["full_name"], "date_of_birth": DANA["date_of_birth"], "document_number": "533401288", "issue_date": "2024-05-01", "expiry_date": "2034-05-01"}

    def test_the_portal_gets_the_readings_before_there_is_an_application(self):
        self.read_as(self.waits(), "Passport", self.values)
        self.parts.link.keys["FERNHAVEN_CRM_KEY_CLIENT_PORTAL"] = KEY
        found = self.browser().get(f"/link/paper-readings/{self.photo_id}", headers={"Authorization": f"Bearer {KEY}"}).json()
        self.assertEqual((found["ready"], {one["key"]: one["first"] for one in found["values"]}), (True, {"full_name": "Dana Okoro", "date_of_birth": "1988-05-14"}))

    def test_a_paper_waits_for_its_form_and_is_nobodys_until_then(self):
        """Also when the paper names a client whom we have."""
        known = self.rows("people")[0]
        item = self.read_as(self.waits(), "Passport", self.values | {"full_name": known["full_name"], "date_of_birth": known["date_of_birth"]})
        papers = len(self.parts.database.rows("papers"))
        self.portal.take_all()
        self.assertEqual((self.item(item)["state"], self.item(item)["client_id"], len(self.parts.database.rows("papers"))), ("Read", None, papers))
        self.assertNotIn("My paper", self.sign_in("newbusiness").get("/check").text)

    def test_the_paper_goes_to_the_new_client_after_the_form(self):
        paper = self.read_as(self.waits(), "Passport", self.values)
        form = self.read_form(self.apply((self.photo_id, "Photo ID")))
        self.portal.take_all()
        self.assertEqual(self.item(paper)["state"], "Read")
        self.confirmed(form)
        self.assertEqual((self.item(paper)["state"], self.item(paper)["client_id"]), ("Saved by the AI", NEW))
        self.assertEqual([(row["type"], row["person_id"]) for row in self.rows("papers", NEW)], [("Application form", None), ("Passport", f"{NEW}-1")])

    def test_a_paper_that_is_read_after_the_form_was_confirmed_goes_there_too(self):
        self.confirmed(self.read_form(self.apply((self.photo_id, "Photo ID"))))
        self.assertEqual(self.read_as(self.waits(), "Passport", self.values)["client_id"], NEW)

    def test_a_paper_of_somebody_else_waits_for_a_person(self):
        paper = self.read_as(self.waits(), "Passport", self.values | {"full_name": "Imogen Harte", "date_of_birth": "1970-01-02"})
        self.confirmed(self.read_form(self.apply((self.photo_id, "Photo ID"))))
        self.assertEqual(self.item(paper)["state"], "Please check")

    def test_a_form_of_a_known_client_leaves_the_papers_to_a_person(self):
        paper = self.read_as(self.waits(), "Passport", self.values)
        form = self.read_form(self.apply((self.photo_id, "Photo ID")))
        self.parts.saving.same_person(form["id"], {"name": "newbusiness", "person": "Nadia Osei", "job": "New Business"}, 1, "FW1018")
        self.portal.take_all()
        self.assertEqual((self.item(paper)["state"], self.item(paper)["client_id"]), ("Please check", None))
        self.assertEqual(self.status().json(), {"status": "Being checked", "papers": []})

    def test_a_form_that_is_not_used_ends_its_papers_too(self):
        paper = self.read_as(self.waits(), "Passport", self.values)
        form = self.read_form(self.apply((self.photo_id, "Photo ID")))
        self.parts.saving.reject(form["id"], {"name": "newbusiness", "person": "Nadia Osei", "job": "New Business"}, 1)
        self.portal.take_all()
        self.assertEqual(self.item(paper)["state"], "Not used")
        self.assertEqual(self.status().json(), {"status": "Closed", "papers": []})

    def test_a_paper_without_an_application_goes_after_a_day(self):
        item = self.waits()
        file = self.parts.intake.folder / item["file"]
        with self.parts.database.change() as db:
            db.execute("UPDATE portal_papers SET came = ?", (self.now,))
        self.read_as(item, "Passport", self.values)
        self.now += 86_000
        self.portal.take_all()
        self.assertTrue(file.exists())
        self.now += 1_000
        self.portal.take_all()
        self.assertFalse(file.exists())
        self.assertEqual((self.item(item)["state"], self.item(item)["reading"]), ("Not used", None))
        self.assertNotIn("Dana Okoro", json.dumps(self.item(item)))

    def test_a_paper_that_an_application_names_stays(self):
        self.apply((self.photo_id, "Photo ID"))
        self.now += 100_000
        self.portal.take_all()
        self.assertEqual(self.waits()["state"], "Waiting")

    def test_the_same_paper_in_a_second_try_is_the_same_paper(self):
        data = photo()
        first, second = self.paper_beside(data=data), self.paper_beside(data=data)
        self.apply((second, "Photo ID"))
        self.assertEqual(self.portal.readings(first), {"ready": False})
        self.assertEqual(self.portal.readings(second), {"ready": False})


class Status(ApplicationTest):
    def test_only_the_portal_gets_it_and_an_unknown_number_is_not_there(self):
        self.apply()
        self.assertEqual((self.status(key="wrong").status_code, self.status("P11111111").status_code, self.status().status_code), (401, 404, 200))
        self.parts.link.keys["FERNHAVEN_CRM_KEY_CORE_ADMIN_SYSTEM"] = "another"
        self.assertEqual(self.status(key="another").status_code, 403)

    def test_a_possible_second_record_is_never_told(self):
        """The same word for a stranger and for a person whom we have."""
        known = self.rows("people")[0]
        item = self.read_form(self.apply(), [DANA | {"full_name": known["full_name"], "date_of_birth": known["date_of_birth"]}])
        self.assertIn(CLIENT_OF(known), " ".join(item["failed"]))
        self.assertEqual(self.status().json(), {"status": "Received", "papers": []})

    def test_the_five_words(self):
        self.confirmed(self.read_form(self.apply()))
        for stage, missing, word, papers in (("Application in progress", (), "Being checked", []), ("Application in progress", ("Photo ID of Dana Okoro", "Signature"), "We need something from you", ["Photo ID"]),
                                             ("Application in progress", None, "Being checked", []), ("Application in progress", ("Signature",), "Being checked", []), ("A word that nobody knows", (), "Being checked", [])):
            with self.subTest(stage=stage):
                self.stage(stage, missing)
                self.assertEqual(self.status().json(), {"status": word, "papers": papers})
                self.assertIn(word, FIVE)

    def test_it_is_the_view_of_somebody_outside_new_business(self):
        """New Business sees more, such as a paper that the AML team asked for."""
        self.confirmed(self.read_form(self.apply()))
        self.stage("Application in progress")
        self.status()
        self.assertEqual([one[2] for one in self.section.sent if one[1] == "/new-clients-link/clients"][-1], "service")

    def test_a_paper_that_we_still_look_at_is_not_asked_for(self):
        file = self.paper_beside()
        self.confirmed(self.read_form(self.apply((file, "Photo ID"))))
        self.stage("Application in progress", ("Photo ID of Dana Okoro",))
        self.assertEqual(self.status().json(), {"status": "Being checked", "papers": []})

    def test_closed(self):
        self.confirmed(self.read_form(self.apply()))
        with self.parts.database.change() as db:
            db.execute("UPDATE clients SET status = 'Application closed' WHERE client_id = ?", (NEW,))
        self.assertEqual(self.status().json(), {"status": "Closed", "papers": []})

    def test_open_only_when_the_client_is_open_here_too(self):
        self.confirmed(self.read_form(self.apply()))
        self.stage("Client, open")
        self.assertEqual(self.status().json()["status"], "Being checked")
        with self.parts.database.change() as db:
            db.execute("UPDATE clients SET status = 'Open' WHERE client_id = ?", (NEW,))
        self.assertEqual(self.status().json()["status"], "Open. You can register now")

    def test_without_an_answer_of_new_clients_there_is_no_word(self):
        self.confirmed(self.read_form(self.apply()))
        self.section.away = True
        self.assertEqual(self.status().status_code, 503)


def CLIENT_OF(person):
    return person["client_id"]


if __name__ == "__main__":
    unittest.main()
