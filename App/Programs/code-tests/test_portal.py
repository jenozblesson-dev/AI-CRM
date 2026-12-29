"""The files between the CRM and the client portal."""
import io
import json
import re
import secrets
import unittest

from helpers import AppTest
from PIL import Image
from pypdf import PdfWriter

from app import updates
from app.model import ModelStopped

CLIENT, JOINT, HELD, COMPANY = "FW1018", "FW1020", "FW1010", "FW1021"
AT = "2027-01-04T09:12:30"
KEY = "made-new-for-this-test"


def pdf():
    data = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.add_metadata({"/Title": secrets.token_hex(8)})
    writer.write(data)
    return data.getvalue()


def photo():
    data = io.BytesIO()
    Image.effect_noise((60, 60), 90).save(data, "PNG")
    return data.getvalue()


class Writer:
    """In the place of the AI model, for a draft reply."""
    def __call__(self, body):
        asked = body["format"]["properties"]
        return {"message": {"content": json.dumps({"reply": "It arrives soon."} if "reply" in asked else {"question": ""})}}


class ListensForComplaints:
    """In the place of the note reader. It hears a complaint in the word "unfair"."""
    def __init__(self):
        self.asked, self.stopped = [], False

    def of_client(self, text, how, order):
        if self.stopped:
            raise ModelStopped("Ollama is not running")
        self.asked.append(text)
        sounds = "unfair" in text
        return {"complaint": sounds, "complaint_doubt": "unfair" if sounds else ""}


class PortalTest(AppTest):
    def setUp(self):
        super().setUp()
        self.set_up()
        self.join()

    def join(self):
        self.portal = self.parts.portal
        self.portal.out = self.folder.parent / "file maker inbox"
        self.portal.reader = self.reader = ListensForComplaints()

    def send(self, kind, client=CLIENT, **more):
        name = secrets.token_hex(16)
        (self.portal.inbox / f"{name}.json").write_text(json.dumps({"kind": kind, "client": client, "at": AT} | more), encoding="utf-8")
        self.portal.take_all()
        return name

    def message(self, words="When does my money arrive?", about="Question", to=("service",), item=None, client=CLIENT, **more):
        self.send("message", client, words=words, about=about, to=list(to), item=item or secrets.token_hex(8), **more)

    def paper(self, data, type="Not sorted", client=CLIENT, name="My paper", ending=".pdf"):
        file = f"{secrets.token_hex(16)}{ending}"
        (self.portal.papers / file).write_bytes(data)
        (self.portal.papers / f"{file}.json").write_text(json.dumps({"client": client, "at": AT, "name": name, "file": file, "type": type}), encoding="utf-8")
        self.portal.take_all()
        return file

    def rows(self, part, client=CLIENT, **more):
        return [row for row in self.parts.database.rows(part) if row["client_id"] == client and all(row[key] == value for key, value in more.items())]

    def new_tasks(self, client=CLIENT):
        return [(row["owner"], row["what"], row["due"]) for row in self.rows("tasks", client, came_from="The client portal")]

    def file_of(self, client=CLIENT):
        self.portal.write()
        return json.loads((self.portal.out / "crm" / f"{client}.json").read_text(encoding="utf-8"))

    def door(self):
        self.portal.write()
        return {line["client"]: line for line in json.loads((self.portal.out / "door.json").read_text(encoding="utf-8"))}


class Messages(PortalTest):
    def test_a_question_becomes_one_contact_and_one_task_to_reply(self):
        self.message(item="a1")
        contact = self.rows("contacts", how="Secure message", date="2027-01-04")[-1]
        self.assertEqual((contact["direction"], contact["what_was_said"], contact["written_by"]), ("From client", "When does my money arrive?", "The client, on the portal"))
        [(owner, what, due)] = self.new_tasks()
        self.assertEqual((owner, what), ("Farah Linton", "Reply to the secure message"))
        self.assertGreater(due, "2027-01-04")
        self.assertEqual(list(self.portal.inbox.glob("*.json")), [])
        self.assertIn("When does my money arrive?", self.sign_in("service").get(f"/clients/{CLIENT}?part=activities").text)

    def test_the_same_item_makes_nothing_new_and_the_same_words_with_another_item_do(self):
        before = len(self.rows("contacts"))
        self.message(item="a1")
        self.message(item="a1")
        self.assertEqual(len(self.rows("contacts")), before + 1)
        self.message(item="a2", about="Danger", to=("clientcare", "teamleader"))
        self.assertEqual(len(self.rows("contacts")), before + 2)

    def test_each_kind_goes_to_the_people_named(self):
        for about, to, owners in (("Needs support", ["clientcare"], ["Sadie Holm"]), ("Personal data", ["dpo"], ["Imogen Faraday"]), ("Letter of somebody else", ["dpo"], ["Imogen Faraday"]),
                                  ("Not sorted", ["clientcare"], ["Sadie Holm"]), ("Pressure by a caller", ["clientcare", "teamleader"], ["Maren Holloway", "Sadie Holm"])):
            with self.subTest(about=about):
                before = self.new_tasks()
                self.message(about=about, to=to)
                new = self.new_tasks()[len(before):]
                self.assertEqual(sorted(one[0] for one in new), owners)
                self.assertEqual({one[2] for one in new}, {"2027-01-04"})

    def test_an_unknown_kind_counts_as_not_sorted_and_unknown_names_are_dropped(self):
        self.message(about="Approve my withdrawal", to=["mlro", "admin"])
        [(owner, what, _)] = self.new_tasks()
        self.assertEqual(owner, "Maren Holloway")
        self.assertNotIn("Approve", what)
        self.assertEqual(self.parts.intake.all()[0]["reading"]["note"]["portal"], "Not sorted")

    def test_danger_shows_an_alert_to_client_care_and_the_team_leader_until_one_has_read_it(self):
        self.message("I can't go on.", "Danger", ("clientcare", "teamleader"))
        number = self.parts.intake.all()[0]["id"]
        for name in ("clientcare", "teamleader"):
            self.assertIn(f"/alerts/{number}", self.sign_in(name).get("/").text)
        self.assertNotIn(f"/alerts/{number}", self.sign_in("service").get("/").text)
        self.assertEqual(self.sign_in("service").post(f"/alerts/{number}", follow_redirects=False).status_code, 404)
        self.sign_in("clientcare").post(f"/alerts/{number}")
        self.assertNotIn(f"/alerts/{number}", self.sign_in("teamleader").get("/").text)

    def test_an_alert_that_does_not_come_from_the_portal_is_still_only_for_the_team_leader(self):
        self.message("I can't go on.", "Danger", ("teamleader",))
        self.assertNotIn("/alerts/", self.sign_in("clientcare").get("/").text)

    def test_a_complaint_goes_to_the_complaints_agent_at_once_with_its_day(self):
        self.message("You lost my form and nobody called.", "Complaint", ("complaints",))
        [file] = list(self.inbox.glob("*.eml"))
        text = file.read_text(encoding="utf-8")
        self.assertIn("From: Fernhaven Wealth CRM <crm@fernhaven.example>", text)
        self.assertIn("04 Jan 2027", text)
        self.assertIn(CLIENT, text)
        self.assertIn("You lost my form", text)
        self.assertEqual(self.new_tasks(), [])
        contact = self.rows("contacts", how="Secure message")[-1]["contact_id"]
        self.assertIn("The reply comes from there", self.sign_in("service").post(f"/contacts/{contact}/reply").text)

    def test_a_complaint_waits_when_the_complaints_agent_cannot_be_reached(self):
        self.inbox.rmdir()
        self.message("You lost my form.", "Complaint", ("complaints",))
        self.inbox.mkdir()
        self.parts.passing.again()
        self.assertEqual(len(list(self.inbox.glob("*.eml"))), 1)

    def test_the_own_reader_looks_at_every_other_message_for_a_complaint(self):
        self.message("This is unfair.", item="a1")
        self.message("Thank you.", item="a2")
        self.message("You lost my form.", "Complaint", ("complaints",), "a3")
        self.reader.stopped = True
        self.portal.look_for_complaints()
        self.reader.stopped = False
        self.portal.look_for_complaints()
        self.portal.look_for_complaints()
        self.assertEqual(self.reader.asked, ["This is unfair.", "Thank you."])
        waits = [one for one in self.parts.intake.all() if one["state"] == "Please check"]
        self.assertEqual([one["reading"]["note"]["text"] for one in waits], ["This is unfair."])
        tasks = self.new_tasks()
        self.one_click(waits[0]["id"], note_complaint="Yes")
        self.assertEqual(self.rows("contacts", how="Secure message")[0]["what_was_said"].split(" Passed")[0], "This is unfair.")
        self.assertEqual(self.new_tasks(), tasks)
        self.assertEqual(len(list(self.inbox.glob("*.eml"))), 2)

    def test_a_message_cannot_be_undone_because_the_client_sees_it(self):
        self.message()
        number = self.parts.intake.all()[0]["id"]
        self.assertNotIn(f'action="/added/{number}/undo"', self.sign_in("teamleader").get(f"/added/{number}").text)

    def test_what_is_not_in_the_agreed_form_is_set_aside(self):
        before = len(self.rows("contacts"))
        for wrong in ({"client": "FW9999"}, {"words": ""}, {"item": None}, {"at": "soon"}, {"kind": "order"}, {"words": 7}):
            with self.subTest(wrong=wrong):
                self.send(**({"kind": "message", "words": "Hello", "about": "Question", "to": ["service"], "item": secrets.token_hex(4)} | wrong))
                self.assertEqual(list(self.portal.inbox.glob("*.json")), [])
        self.assertEqual(len(self.rows("contacts")), before)
        self.assertEqual(len(list((self.portal.inbox / "not taken").glob("*.json"))), 6)

    def test_the_data_protection_officer_has_the_task_on_home_and_can_close_it(self):
        self.message("Send me all my data.", "Personal data", ("dpo",))
        officer = self.sign_in("dpo")
        page = officer.get("/").text
        number = re.search(r'action="/own-tasks/(K\d+)"', page)[1]
        self.assertEqual(self.sign_in("complaints").post(f"/own-tasks/{number}").status_code, 404)
        officer.post(f"/own-tasks/{number}")
        self.assertNotIn(number, officer.get("/").text)


class Changes(PortalTest):
    def ask(self, field="email", new="new@mail.example", old=None, client=CLIENT, **more):
        held = self.parts.saving.changes.held(client, f"{client}-1")
        self.send("change", client, to="service", field=field, old=held[field] if old is None else old, new=new, **more)
        return self.portal.changes()[-1]

    def decide(self, one, who="service", do="confirm", way="way_called"):
        return self.sign_in(who).post(f"/portal-changes/{one['id']}", data={"do": do, "way": way})

    def test_a_change_waits_for_a_person_who_says_how_they_know(self):
        one = self.ask()
        self.assertIn("new@mail.example", self.sign_in("service").get("/check").text)
        self.assertNotIn("new@mail.example", self.sign_in("newbusiness").get("/check").text)
        self.assertEqual(self.decide(one, "newbusiness").status_code, 404)
        self.assertIn("Choose how you know", self.decide(one, way="").text)
        self.assertNotEqual(self.rows("clients")[0]["email"], "new@mail.example")
        self.decide(one)
        self.assertEqual(self.rows("clients")[0]["email"], "new@mail.example")
        self.assertEqual(self.portal.changes(), [])
        self.assertEqual(self.file_of()["contact"]["email"], "new@mail.example")

    def test_an_address_keeps_its_day_and_changes_the_main_contact(self):
        self.decide(self.ask("address", "4 New Road, Leeds, LS1 4AB"))
        found = self.file_of()["contact"]
        self.assertEqual((found["address"], found["address_changed_on"]), ("4 New Road, Leeds, LS1 4AB", "2027-01-04"))

    def test_a_new_phone_number_not_confirmed_on_the_old_one_needs_the_team_leader(self):
        self.decide(self.ask("phone", "07700 900777"), way="way_on_the_phone")
        self.assertNotEqual(self.rows("clients")[0]["phone"], "07700 900777")
        [waiting] = self.parts.saving.changes.waiting()
        self.sign_in("teamleader").post(f"/changes/{waiting['id']}", data={"decision": "confirm"})
        self.assertEqual(self.rows("clients")[0]["phone"], "07700 900777")

    def test_a_new_phone_number_confirmed_on_the_old_one_does_not(self):
        self.decide(self.ask("phone", "07700 900777"))
        self.assertEqual(self.rows("clients")[0]["phone"], "07700 900777")

    def test_another_old_value_is_shown_first(self):
        self.ask(old="somebody@mail.example")
        self.assertIn("somebody@mail.example", self.sign_in("service").get("/check").text)

    def test_a_change_can_be_ended_only_after_the_days_of_the_rule_and_a_letter_goes_out(self):
        one = self.ask()
        self.assertNotIn('value="end"', self.sign_in("service").get("/check").text)
        self.assertEqual(self.decide(one, do="end").status_code, 404)
        with self.parts.database.change() as db:
            db.execute("UPDATE portal_changes SET asked_on = '2026-12-30'")
        self.assertIn('value="end"', self.sign_in("service").get("/check").text)
        self.decide(one, do="end", way="")
        self.assertEqual(self.portal.changes(), [])
        with self.parts.database.change() as db:
            [(to, words)] = db.execute("SELECT send_to, words FROM outbox").fetchall()
        self.assertEqual(to, self.rows("people")[0]["address"])
        self.assertNotIn("new@mail.example", words)
        self.assertEqual(self.rows("contacts", how="Letter")[-1]["direction"], "To client")
        self.assertNotIn("could not reach", json.dumps(self.file_of()["messages"]))

    def test_not_used_changes_nothing(self):
        before = self.rows("clients")
        self.decide(self.ask(), do="no", way="")
        self.assertEqual((self.rows("clients"), self.portal.changes()), (before, []))

    def test_the_paper_that_proves_an_address_is_linked(self):
        file = self.paper(photo(), ending=".png")
        self.ask("address", "4 New Road, Leeds, LS1 4AB", paper=file)
        self.assertIn(f'href="/added/{self.parts.intake.all()[0]["id"]}"', self.sign_in("service").get("/check").text)


class OtherItems(PortalTest):
    def test_a_case_a_stop_and_a_reply_that_came_back_become_tasks(self):
        self.send("case", to=["clientcare", "teamleader"], what="The client says that somebody asked them to move money.", account="AC1018-1", amount="900")
        self.assertEqual(sorted(one[0] for one in self.new_tasks()), ["Maren Holloway", "Sadie Holm"])
        self.send("stop", to=["service"], what="The client asks to stop a request.", number="W022")
        self.assertIn("W022", self.new_tasks()[-1][1])
        self.portal.reply(CLIENT, "Your payment is on its way.", "a1", {"name": "clientcare", "person": "Sadie Holm"})
        number = self.file_of()["messages"][-1]["number"]
        self.send("reply back", number=number, writer="clientcare", reason="It has a number of another client.")
        owner, what, _ = self.new_tasks()[-1]
        self.assertEqual(owner, "Sadie Holm")
        self.assertIn("It has a number of another client.", what)
        self.assertIn("was not shown", next(row["what_was_said"] for row in self.rows("contacts") if row["contact_id"] == number))

    def test_a_reply_of_another_client_cannot_come_back(self):
        self.portal.reply(CLIENT, "Your payment is on its way.", "a1", {"name": "clientcare", "person": "Sadie Holm"})
        self.send("reply back", COMPANY, number=self.file_of()["messages"][-1]["number"], writer="clientcare", reason="No")
        self.assertEqual(self.new_tasks(COMPANY), [])


class Papers(PortalTest):
    def test_a_wishes_form_is_filed_by_code_and_seen_only_by_those_who_may(self):
        self.paper(pdf(), "Wishes form")
        self.assertEqual([one for one in self.new_tasks()], [("Farah Linton", "A new wishes form came from the portal.", "2027-01-04")])
        self.assertEqual(self.parts.intake.all(), [])
        address = re.search(r'href="(/wishes/\d+)"', self.sign_in("service").get(f"/clients/{CLIENT}").text)[1]
        for name, code in (("service", 200), ("clientcare", 200), ("dpo", 200), ("newbusiness", 404), ("mlro", 404), ("complaints", 404)):
            browser = self.sign_in(name)
            self.assertEqual((name, browser.get(address).status_code), (name, code))
            self.assertEqual("/wishes/" in browser.get(f"/clients/{CLIENT}").text, code == 200, name)

    def test_the_copy_for_one_person_has_the_wishes_form_with_its_warning(self):
        self.paper(pdf(), "Wishes form")
        given = self.sign_in("dpo").post(f"/one-person/{CLIENT}", data={"person": f"{CLIENT}-1"})
        from pypdf import PdfReader
        text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(given.content)).pages)
        self.assertIn("Names other people. Check before you send this.", " ".join(text.split()))

    def test_a_wishes_form_that_is_no_pdf_is_set_aside(self):
        self.paper(photo(), "Wishes form", ending=".png")
        self.assertEqual(self.new_tasks(), [])
        self.assertEqual(len(list((self.portal.papers / "not taken").iterdir())), 2)

    def test_a_paper_waits_until_its_line_stands_beside_it(self):
        (self.portal.papers / "abc.pdf").write_bytes(pdf())
        self.portal.take_all()
        self.assertEqual(self.parts.intake.all(), [])

    def test_another_paper_is_read_like_every_paper_also_with_an_unknown_type_or_name(self):
        self.paper(photo(), "Approved form", name="Wishes form.pdf", ending=".png")
        [item] = self.parts.intake.all()
        self.assertEqual((item["state"], item["name"], self.new_tasks()), ("Waiting", "Wishes form.png", []))

    def read(self, file, client=CLIENT, **values):
        """The paper as the reader gives it. Then the CRM decides what happens with it."""
        item = next(one for one in self.parts.intake.all() if one["state"] == "Waiting")
        reading = {"type": "Proof of address", "type_by_rule": "Proof of address", "is_picture": False, "client": {"client": client, "person": f"{client}-1", "several": []}, "order": "", "bank_details": False, "note": None,
                   "values": [{"key": key, "name": key, "value": value, "person": None, "second": second, "place": ""} for key, (value, second) in values.items()]}
        self.parts.intake.update(item["id"], state="Read", reading=json.dumps(reading))
        self.parts.intake.finish(item["id"])
        return self.parts.intake.get(item["id"])

    def test_a_paper_about_another_client_waits_for_a_person(self):
        other = self.rows("people", COMPANY)[0]
        item = self.read(self.paper(photo(), ending=".png"), COMPANY, full_name=(other["full_name"], None), date_of_birth=(other["date_of_birth"], None), issue_date=("2026-12-01", None))
        self.assertEqual(item["state"], "Please check")
        self.assertIn(CLIENT, " ".join(item["failed"]))

    def link(self, file, key=KEY):
        self.parts.link.keys["FERNHAVEN_CRM_KEY_CLIENT_PORTAL"] = KEY
        return self.browser().get(f"/link/paper-readings/{file}", headers={"Authorization": f"Bearer {key}"})

    def test_the_portal_gets_both_readings_of_its_own_paper(self):
        file = self.paper(photo(), ending=".png")
        self.assertEqual(self.link(file).json(), {"ready": False})
        person = self.rows("people")[0]
        item = self.read(file, full_name=(person["full_name"], None), address=("4 New Road, Leeds, LS1 4AB", "4 New Road, Leeds, LS1 4A8"), issue_date=("2026-12-01", None))
        self.assertEqual(self.link(file).json(), {"ready": True, "values": [{"key": "full_name", "first": person["full_name"], "second": None}, {"key": "address", "first": "4 New Road, Leeds, LS1 4AB", "second": "4 New Road, Leeds, LS1 4A8"}]})
        self.parts.intake.update(item["id"], reading=json.dumps(item["reading"] | {"is_picture": True}))
        self.assertEqual(self.link(file).json()["values"][0]["second"], person["full_name"])

    def test_no_other_paper_no_wishes_form_and_no_wrong_key(self):
        file, form = self.paper(photo(), ending=".png"), self.paper(pdf(), "Wishes form")
        self.assertEqual(self.link(file, "wrong").status_code, 401)
        for name in (form, "0" * 32 + ".pdf", self.parts.intake.all()[0]["file"]):
            self.assertEqual(self.link(name).status_code, 404)
        self.parts.link.keys["FERNHAVEN_CRM_KEY_CORE_ADMIN_SYSTEM"] = "another"
        self.assertEqual(self.link(file, "another").status_code, 403)


class Out(PortalTest):
    def test_nothing_is_written_without_a_place(self):
        self.portal.out = None
        self.portal.write()
        self.assertFalse((self.folder.parent / "file maker inbox").exists())

    def test_the_file_of_a_client_has_only_the_agreed_fields(self):
        found = self.file_of(JOINT)
        self.assertEqual(set(found), {"format", "client", "made_at", "for", "holders", "contact", "messages", "papers_needed", "complaints"})
        self.assertEqual((found["for"], found["holders"]), ("Samir Haddadin", ["Samir Haddadin", "Leila Haddadin"]))
        self.assertEqual(set(found["contact"]), {"email", "phone", "address", "address_changed_on"})
        self.assertEqual(found["papers_needed"], [{"kind": "Photo ID", "since": "2026-12-31"}])
        self.assertEqual((found["messages"], found["complaints"]), ([], []))

    def test_the_door_says_who_may_register(self):
        door = self.door()
        self.assertEqual((len(door), sum(line["may_register"] for line in door.values())), (40, 23))
        self.assertEqual(set(door[CLIENT]), {"client", "date_of_birth", "phone", "phone_changed_on", "may_register"})
        self.assertFalse(door[COMPANY]["may_register"])

    def test_all_files_have_the_same_time_and_are_written_again_each_time(self):
        self.portal.write()
        first = {file.name: file.stat().st_mtime_ns for file in (self.portal.out / "crm").glob("*.json")}
        self.portal.write()
        files = list((self.portal.out / "crm").glob("*.json"))
        self.assertEqual(len(files), 39)  # the one whose account is not open has none
        self.assertEqual(len({json.loads(file.read_text(encoding="utf-8"))["made_at"] for file in files}), 1)
        self.assertTrue(all(file.stat().st_mtime_ns > first[file.name] for file in files))

    def test_only_messages_for_the_client_and_from_the_portal_go_out(self):
        self.message("When does my money arrive?", item="a1")
        self.sign_in("service").post("/contacts", data={"client": CLIENT, "date": "2027-01-04", "how": "Phone", "direction": "To client", "reason": "Withdrawal", "what_was_said": "Client sounded confused", "for_client": "Your money arrives on Friday."})
        self.sign_in("service").post("/contacts", data={"client": CLIENT, "date": "2027-01-04", "how": "Phone", "direction": "To client", "reason": "Withdrawal", "what_was_said": "Only for us"})
        found = self.file_of()["messages"]
        self.assertEqual([(one["from"], one["words"]) for one in found], [("client", "When does my money arrive?"), ("us", "Your money arrives on Friday.")])
        self.assertEqual({key: found[1][key] for key in ("writer", "answers")}, {"writer": "service", "answers": None})
        self.assertNotIn("writer", found[0])

    def test_a_reply_to_a_portal_message_goes_to_the_portal_with_the_item_it_answers(self):
        self.message(item="a1")
        contact = self.rows("contacts", how="Secure message")[-1]["contact_id"]
        self.parts.replies.model.send = Writer()
        service = self.sign_in("service")
        page = service.post(f"/contacts/{contact}/reply").text
        address = re.search(r'action="(/replies/\d+)"', page)[1]
        self.assertIn("on the portal", page)
        service.post(address, data={"do": "send", "words": "Dear Nadia, it arrives on Friday."})
        last = self.file_of()["messages"][-1]
        self.assertEqual((last["from"], last["words"], last["writer"], last["answers"]), ("us", "Dear Nadia, it arrives on Friday.", "service", "a1"))
        self.assertEqual(self.rows("tasks", came_from="The client portal", status="Open"), [])
        with self.parts.database.change() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)

    def test_a_paper_that_a_person_asks_for_until_it_comes(self):
        service = self.sign_in("service")
        service.post(f"/clients/{CLIENT}/portal-paper", data={"kind": "Proof of address"})
        service.post(f"/clients/{CLIENT}/portal-paper", data={"kind": "Source of wealth evidence"})
        self.assertEqual(self.file_of()["papers_needed"], [{"kind": "Proof of address", "since": "2027-01-04"}])
        self.assertEqual(len(self.new_tasks()), 0)
        self.assertEqual([row["what"] for row in self.rows("tasks") if row["owner"] == "Farah Linton"], ["Check that the client has sent this on the portal: Proof of address"])
        self.parts.database.add("papers", paper_id="D3999", client_id=CLIENT, person_id=f"{CLIENT}-1", type="Proof of address", issue_date="2026-12-20", added_on="2027-01-04", added_by="x", file="x.pdf")
        self.assertEqual(self.file_of()["papers_needed"], [])

    def test_the_file_is_the_same_with_and_without_a_stop(self):
        self.message(client=HELD)
        def both():
            found = self.file_of(HELD)
            return {**found, "made_at": ""}, self.door()[HELD]
        held = both()
        with self.parts.database.change() as db:
            db.execute("UPDATE withdrawals SET status = 'In progress', note = NULL WHERE client_id = ?", (HELD,))
        self.assertEqual(both(), held)
        self.assertNotRegex(json.dumps(held), r"(?i)\bhold\b|stop|reason|risk")

    def test_a_possible_client_has_no_file(self):
        with self.parts.database.change() as db:
            db.execute("UPDATE clients SET status = 'Not open yet' WHERE client_id = ?", (CLIENT,))
        self.portal.write()
        self.assertFalse((self.portal.out / "crm" / f"{CLIENT}.json").exists())
        self.assertFalse(self.door()[CLIENT]["may_register"])


class Complaints(PortalTest):
    def update(self, number, words, day="2027-01-04", about="CMP-0007"):
        with self.parts.database.change() as db:
            db.execute("INSERT INTO updates VALUES (?, ?, ?, ?, ?, ?)", (updates.COMPLAINTS, number, CLIENT, about, day, words))
        return self.file_of()["complaints"]

    def test_a_complaint_is_shown_only_after_the_acknowledgement(self):
        self.assertEqual(self.update(1, "Complaint received"), [])
        self.assertEqual(self.update(2, "Waiting for a decision"), [])
        self.assertEqual(self.update(3, "Acknowledgement sent"), [{"number": "CMP-0007", "day": "2027-01-04", "update": "Acknowledgement sent"}])

    def test_the_newest_step_counts_and_closed_changes_nothing(self):
        self.update(1, "Acknowledgement sent")
        self.assertEqual(self.update(2, "Final letter sent")[0]["update"], "Final letter sent")
        self.assertEqual(self.update(3, "Complaint closed")[0]["update"], "Final letter sent")
        self.assertEqual(len(self.update(4, "Acknowledgement sent", about="CMP-0009")), 2)


if __name__ == "__main__":
    unittest.main()
