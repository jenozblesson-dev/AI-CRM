"""The section "New clients" and its link. The part behind it is a pretend one, or a small server that says what it was sent."""
import asyncio
import base64
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from html import unescape
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from helpers import PROJECT, AppTest, PretendModel, PretendNeighbour
from right_notes import NOTES, RightNotes, as_email
from right_plans import plan
from test_new_clients import IMOGEN
from test_saving import SavingTest

from app import access, saving, section
from app.records import Hidden
from app.texts import say

ROWAN = "FW1016"
PAGE = section.Reply(200, {"Content-Type": "text/html; charset=utf-8", "X-Section-Title": "New%20clients%3A%20Zo%C3%AB", "X-Section-Place": "Please check"}, "<h1>Zoë</h1>".encode())
TASK = {"application_id": "AP-0001", "client_id": ROWAN, "client_name": "Rowan <b>Ackerley", "words": "Read the reply", "more": 2, "late": True, "due_on": "2027-01-11", "address": "/new-clients/please-check/7"}


class SectionTest(AppTest):
    def setUp(self):
        super().setUp()
        self.set_up()
        self.complaints = PretendNeighbour([])
        self.parts.records.others.neighbours["complaints"] = self.complaints
        self.tool = self.browser()
        self.tool.headers["Authorization"] = f"Bearer {self.section.crm_key}"

    def post(self, what, client=ROWAN, **sent):
        return self.tool.post(f"/link/new-clients/{client}/{what}", json=sent)

    def row(self, part="clients", client=ROWAN):
        return next(row for row in self.parts.database.rows(part) if row["client_id"] == client)

    def open_it(self, **more):
        return self.post("status", status="Open", application_id="AP-0001", opening=1, **more)


class Pages(SectionTest):
    """S6: one sign-in, and the pages of the part inside the CRM's."""
    def test_a_page_of_the_part_stands_inside_the_page_of_the_crm(self):
        self.section.pages["/new-clients/applications/1?view=papers"] = PAGE
        text = self.sign_in("newbusiness").get("/new-clients/applications/1?view=papers").text
        self.assertIn("<h1>Zoë</h1>", text)
        self.assertIn("New clients: Zoë", re.search("<title>(.*?)</title>", text)[1])
        self.assertIn('href="/new-clients/static/new-clients.css"', text)
        self.assertRegex(text, r'href="/check"[^>]*aria-current=')

    def test_a_new_client_says_that_checks_and_account_are_practice_answers(self):
        """Before and after the account opens, and never on the page of any other client."""
        browser, words = self.sign_in("newbusiness"), say("new_clients_practice")
        self.assertIn(words, browser.get(f"/clients/{ROWAN}").text)
        self.assertEqual(self.open_it().status_code, 200)
        self.assertEqual(self.row()["status"], "Open")
        self.assertIn(words, browser.get(f"/clients/{ROWAN}").text)
        self.assertNotIn(words, browser.get("/clients/FW1001").text)

    def test_the_line_goes_only_when_the_part_says_that_it_uses_the_real_ones(self):
        browser, words = self.sign_in("newbusiness"), say("new_clients_practice")
        self.section.answers["ready"] = {"ready": True, "practice": True}
        self.assertIn(words, browser.get(f"/clients/{ROWAN}").text)
        self.section.answers["ready"] = {"ready": True, "practice": False}
        self.assertNotIn(words, browser.get(f"/clients/{ROWAN}").text)
        self.section.away = True
        self.assertIn(words, browser.get(f"/clients/{ROWAN}").text)

    def test_the_part_hears_from_the_crm_who_asks_and_not_from_the_browser(self):
        self.section.pages["/new-clients/please-check"] = PAGE
        self.sign_in("newbusiness").post("/new-clients/please-check", data={"a": "b"}, headers={"X-Person": "mlro", "X-Section-Key": "mine"})
        self.assertIn(("POST", "/new-clients/please-check", "newbusiness", b"a=b", "application/x-www-form-urlencoded"), self.section.sent)

    def test_without_a_sign_in_or_for_payments_nothing_is_asked(self):
        self.assertEqual(self.browser().get("/new-clients", follow_redirects=False).status_code, 303)
        self.assertEqual(self.sign_in("payments").get("/new-clients/messages").status_code, 404)
        self.assertEqual([one for one in self.section.sent if one[1].startswith("/new-clients/") or one[1] == "/new-clients"], [])

    def test_a_file_and_a_redirect_go_on_as_they_are(self):
        self.section.pages |= {"/new-clients/papers/1": section.Reply(200, {"Content-Type": "application/pdf", "Content-Disposition": "inline", "Set-Cookie": "x=1"}, b"%PDF"),
                               "/new-clients/client/FW1016": section.Reply(303, {"Location": "/new-clients/applications/1", "Content-Type": "text/html"}, b"")}
        browser = self.sign_in("mlro")
        paper = browser.get("/new-clients/papers/1")
        self.assertEqual((paper.content, paper.headers["content-type"], paper.headers["content-disposition"], "set-cookie" in paper.headers), (b"%PDF", "application/pdf", "inline", False))
        self.assertEqual(browser.get("/new-clients/client/FW1016", follow_redirects=False).headers["location"], "/new-clients/applications/1")

    def test_when_the_part_does_not_answer_the_rest_works_on(self):
        self.section.away = True
        browser = self.sign_in("newbusiness")
        for page in ("/new-clients", "/new-clients/messages"):
            answer = browser.get(page)
            self.assertEqual(answer.status_code, 503)
            self.assertIn(say("new_clients_not_reached"), unescape(answer.text))
        for page in ("/", "/tasks", "/check", "/clients", f"/clients/{ROWAN}"):
            self.assertEqual(browser.get(page).status_code, 200, page)

    def test_a_refusal_of_the_part_is_a_page_with_its_number(self):
        self.section.pages["/new-clients/tests"] = section.Reply(403, PAGE.headers, b"<h1>Not for this job</h1>")
        answer = self.sign_in("service").get("/new-clients/tests")
        self.assertEqual((answer.status_code, "Not for this job" in answer.text, "Fernhaven" in answer.text), (403, True, True))

    def test_the_real_request_has_the_key_and_the_person_and_no_cookie(self):
        heard = []

        class Part(BaseHTTPRequestHandler):
            def do_GET(self):
                heard.append((self.path, dict(self.headers)))
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<h1>Yes</h1>")

            def log_message(self, *_):
                pass
        server = HTTPServer(("127.0.0.1", 0), Part)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        real = section.Section(8003)
        real.port = server.server_port
        self.assertEqual(real.send("GET", "/new-clients?x=1", "newbusiness").body, b"<h1>Yes</h1>")
        path, headers = heard[0]
        self.assertEqual((path, headers["X-Section-Key"], headers["X-Person"], "Cookie" in headers), ("/new-clients?x=1", real.key, "newbusiness", False))
        self.assertGreaterEqual(min(len(real.key), len(real.crm_key)), 20)
        self.assertNotEqual(real.key, section.Section(8003).key)

    def test_the_names_of_the_headers_may_be_in_small_letters(self):
        """The real part sends them like this."""
        class Part(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(303 if self.path.endswith("/go") else 200)
                for name, value in {"content-type": "text/html", "x-section-title": "Messages", "x-section-place": "Record", "location": "/new-clients/there"}.items():
                    self.send_header(name, value)
                self.end_headers()

            def log_message(self, *_):
                pass
        server = HTTPServer(("127.0.0.1", 0), Part)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        real = section.Section(8003)
        real.port = server.server_port
        reply = real.send("GET", "/new-clients")
        self.assertEqual((reply.is_page, reply.title, reply.place), (True, "Messages", "Record"))
        self.section.send = real.send
        self.assertEqual(self.sign_in("newbusiness").get("/new-clients/go", follow_redirects=False).headers["location"], "/new-clients/there")

    def test_the_part_gets_its_port_from_the_settings_of_the_crm(self):
        with mock.patch.object(section.subprocess, "Popen") as started:
            real = section.Section(8003)
            real.port = 1
            real.start()
        self.assertEqual(started.call_args.kwargs["env"]["NEW_CLIENTS_PORT"], "1")

    def test_another_program_on_the_port_is_never_asked(self):
        """The old onboarding tool can be open beside the CRM. It must not get the key or the name of a person."""
        with HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as stranger, mock.patch.object(section.subprocess, "Popen") as started:
            real = section.Section(8003)
            real.port = stranger.server_port
            real.start()
            started.assert_not_called()
            with mock.patch.object(section.http.client, "HTTPConnection") as line, self.assertRaises(section.NotReached):
                real.send("GET", "/new-clients", "newbusiness")
            line.assert_not_called()

    def test_the_part_ends_when_the_crm_is_closed_by_force(self):
        """Otherwise it holds its port, and "New clients" cannot be reached after the next start. Closing a window on Windows ends a program like this."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
            (Path(place) / "app").mkdir()
            (Path(place) / "app" / "section.py").write_text("import os, pathlib, time\npathlib.Path('number').write_text(str(os.getpid()))\ntime.sleep(60)\n", encoding="utf-8")
            crm = subprocess.Popen([sys.executable, "-c", "import sys, time\nfrom app import section\n"
                                    "section.settings = lambda: {'new_clients': {'code': sys.argv[1], 'python': '', 'port': 1}}\nsection.Section(8003).start()\ntime.sleep(60)", place], cwd=PROJECT)
            number = Path(place) / "number"
            for _ in range(100):
                if number.exists() and number.read_text():
                    break
                time.sleep(0.1)
            part = int(number.read_text())
            crm.kill()
            crm.wait()
            for _ in range(50):
                if not self.runs(part):
                    return
                time.sleep(0.1)
            os.kill(part, signal.SIGTERM)
            self.fail("The part runs on without the CRM")

    @staticmethod
    def runs(number):
        if os.name == "nt":
            return str(number) in subprocess.run(["tasklist", "/FI", f"PID eq {number}"], capture_output=True, text=True).stdout
        state = Path(f"/proc/{number}/stat")
        return state.exists() and state.read_text().rsplit(")")[-1].split()[0] != "Z"  # Z: ended, and nobody has asked for its result yet

    def test_a_part_that_is_not_there_is_not_reached(self):
        real = section.Section(8003)
        real.port = 1
        with self.assertRaises(section.NotReached):
            real.send("GET", "/new-clients")


class Tasks(SectionTest):
    """S7: one list of tasks and one Please check."""
    def test_new_business_sees_the_items_on_tasks_and_home_without_done(self):
        self.section.answers["tasks"] = {"tasks": [TASK]}
        browser = self.sign_in("newbusiness")
        for page in ("/", "/tasks"):
            box = re.search(r"<section class=\"box\"><h2>New clients: needs you.*?</section>", browser.get(page).text, re.S)[0]
            self.assertIn('href="/new-clients/please-check/7"', box)
            self.assertIn("Rowan &lt;b&gt;Ackerley", box)
            self.assertIn("Late", box)
            self.assertNotIn("Done", box)
        self.assertNotIn("Read the reply", browser.get("/clients/FW1001").text)

    def test_nobody_else_gets_them_and_the_part_is_not_asked(self):
        self.section.answers["tasks"] = {"tasks": [TASK]}
        for name in ("service", "teamleader", "handler1"):
            browser = self.sign_in(name)
            self.assertNotIn("Read the reply", browser.get("/").text + browser.get("/tasks").text)
        self.assertNotIn("/new-clients-link/tasks", [one[1] for one in self.section.sent])

    def test_an_address_outside_the_section_is_no_link(self):
        self.section.answers["tasks"] = {"tasks": [TASK | {"address": "https://example.org"}]}
        self.assertNotIn("example.org", self.sign_in("newbusiness").get("/tasks").text)

    def test_the_second_views_stand_only_where_the_job_may_go(self):
        for name, page, address in (("newbusiness", "/check", "/new-clients/please-check"), ("headcompliance", "/record", "/new-clients/record")):
            self.assertIn(f'href="{address}"', self.sign_in(name).get(page).text)
        self.assertNotIn("/new-clients/please-check", self.sign_in("service").get("/check").text)
        self.assertNotIn("/new-clients/record", self.sign_in("dpo").get("/record").text)


class Link(SectionTest):
    """S6: what the part reads and gives back."""
    def test_only_the_key_of_the_part_opens_it(self):
        self.parts.link.keys["FERNHAVEN_CRM_KEY_PAYMENTS"] = "the key of another tool"
        for key in ("", "Bearer wrong", "Bearer the key of another tool", self.section.crm_key):
            for page in ("", f"/{ROWAN}", f"/{ROWAN}/papers/D001"):
                self.assertEqual(self.browser().get("/link/new-clients" + page, headers={"Authorization": key}).status_code, 401, (key, page))
            self.assertEqual(self.browser().post(f"/link/new-clients/{ROWAN}/status", json={}, headers={"Authorization": key}).status_code, 401)

    def test_the_list_and_the_record_are_only_of_possible_clients(self):
        self.assertEqual(self.tool.get("/link/new-clients").json(), {"clients": [{"client_id": ROWAN, "status": "Not open yet", "confirmed": True}]})
        record = self.tool.get(f"/link/new-clients/{ROWAN}").json()
        self.assertEqual(set(record), {"client", "people", "papers", "confirmed", "contacts", "support_notes", "permissions", "open_complaint", "possible_second_record", "prepared_changes", "opened_by"})
        self.assertEqual((record["client"]["client_name"], record["open_complaint"], record["opened_by"]), ("Rowan Ackerley", "No", None))
        for client in ("FW1001", "FW9999"):
            self.assertEqual(self.tool.get(f"/link/new-clients/{client}").status_code, 404)
            self.assertEqual(self.post("status", client, status="Open", application_id="AP-1", opening=1).status_code, 404)

    def test_an_open_complaint_is_said(self):
        self.complaints.reply = [{"open": "Yes"}]
        self.assertEqual(self.tool.get(f"/link/new-clients/{ROWAN}").json()["open_complaint"], "Yes")
        self.complaints.reply = None  # this copy has no complaints agent
        self.assertEqual(self.tool.get(f"/link/new-clients/{ROWAN}").json()["open_complaint"], "No")

    def test_the_account_opens_once_with_an_adviser_and_can_go_back(self):
        self.assertEqual(self.open_it().status_code, 200)
        first = self.row()
        self.assertEqual((first["status"], first["client_since"], bool(first["looked_after_by"])), ("Open", "2027-01-04", True))
        self.assertEqual(self.open_it().status_code, 200)
        self.assertEqual(self.row(), first)
        self.assertEqual(self.tool.get(f"/link/new-clients/{ROWAN}").json()["opened_by"], "AP-0001")
        self.assertEqual(self.post("status", status="Not open yet", application_id="AP-0001", opening=1).status_code, 200)
        self.assertEqual([self.row()[key] for key in ("status", "client_since", "looked_after_by")], ["Not open yet", None, None])

    def test_no_account_opens_from_a_closed_application_or_without_its_number(self):
        for sent in ({"status": "Open", "application_id": "AP-1"}, {"status": "Open", "opening": 1}, {"status": "Approved", "application_id": "AP-1", "opening": 1}, {"status": "Open", "application_id": "AP-1", "opening": True}):
            self.assertEqual(self.post("status", **sent).status_code, 400, sent)
        self.assertEqual(self.post("status", status="Application closed", application_id="AP-0001", opening=0).status_code, 200)
        self.assertEqual(self.open_it().status_code, 409)
        self.assertEqual(self.row()["status"], "Application closed")

    def test_a_paper_of_the_part_is_filed_once(self):
        sent = {"type": "Company register check", "issue_date": "2027-01-04", "read": {"company_number": "1"}, "file": base64.b64encode(b"%PDF-1.4 a page of a register").decode()}
        number = self.post("papers", **sent).json()["paper_id"]
        self.assertEqual(self.post("papers", **sent).json()["paper_id"], number)
        paper, = self.tool.get(f"/link/new-clients/{ROWAN}").json()["papers"]
        self.assertEqual((paper["paper_id"], paper["read"], paper["confirmed_by"]), (number, {"company_number": "1"}, None))
        self.assertTrue(self.tool.get(f"/link/new-clients/{ROWAN}/papers/{number}").content.startswith(b"%PDF"))
        self.assertEqual(self.tool.get(f"/link/new-clients/{ROWAN}/papers/D001").status_code, 404)

    def test_a_contact_entry_with_the_same_number_takes_the_place_of_the_first(self):
        entry = {"contact_id": "AP-0001-1", "date": "2027-01-04", "how": "Email", "direction": "To client", "what_was_said": "First", "reason": "Other"}
        self.assertEqual(self.post("contacts", **entry).status_code, 200)
        self.assertEqual(self.post("contacts", **entry | {"what_was_said": "Second"}).status_code, 200)
        self.assertEqual([row["what_was_said"] for row in self.parts.database.rows("contacts") if row["contact_id"] == "AP-0001-1"], ["Second"])
        taken = next(row for row in self.parts.database.rows("contacts") if row["client_id"] != ROWAN)["contact_id"]
        self.assertEqual(self.post("contacts", **entry | {"contact_id": taken}).status_code, 409)
        self.assertEqual(self.post("contacts", **entry | {"how": "Pigeon"}).status_code, 400)

    def test_a_confirmed_detail_counts_at_once_and_an_old_value_that_differs_is_refused(self):
        person = self.row("people")
        line = {"application_id": "AP-0001", "contact_id": "C1", "person_id": person["person_id"], "detail": "nationality", "old": person.get("nationality"), "new": "Irish", "who": "newbusiness", "when": "2027-01-04T10:00:00"}
        self.assertEqual([self.post("changes", **line).status_code for _ in range(2)], [200, 200])
        self.assertEqual(self.row("people")["nationality"], "Irish")
        self.assertEqual(self.post("changes", **line | {"new": "French"}).status_code, 409)
        self.assertEqual(self.post("changes", **line | {"detail": "client_id", "old": ROWAN}).status_code, 400)

    def prepare(self, **more):
        return self.post("prepared-changes", **{"application_id": "AP-0001", "contact_id": "C1", "person_id": "", "detail": "email", "old": self.row()["email"], "new": "rowan@new.example"} | more)

    def test_a_new_email_waits_for_new_business_in_please_check(self):
        self.assertEqual([self.prepare().status_code for _ in range(2)], [200, 200])
        self.assertEqual(len(self.parts.new_clients.prepared()), 1)
        self.assertNotIn("rowan@new.example", self.sign_in("service").get("/check").text)
        browser = self.sign_in("newbusiness")
        page = browser.get("/check").text
        self.assertIn("rowan@new.example", page)
        self.assertNotIn("Nothing waits for a person", page)
        self.assertIn("New detail of a possible client", browser.get("/").text)
        way = re.search(r'name="way"[^>]*value="([^"]+)"|<option value="([^"]+)"', page)
        self.assertEqual(browser.post("/prepared/1", data={"do": "confirm", "new": "rowan@new.example", "way": unescape(way[1] or way[2])}, follow_redirects=False).status_code, 303)
        self.assertEqual(self.row()["email"], "rowan@new.example")
        change, = self.tool.get(f"/link/new-clients/{ROWAN}").json()["prepared_changes"]
        self.assertEqual((change["decision"], bool(change["who"])), ("Taken", True))

    def test_a_change_can_be_left_out_and_other_jobs_can_not_decide(self):
        self.prepare()
        self.assertEqual(self.sign_in("service").post("/prepared/1", data={"do": "no"}).status_code, 404)
        old = self.row()["email"]
        self.sign_in("newbusiness").post("/prepared/1", data={"do": "no"})
        self.assertEqual((self.row()["email"], self.parts.new_clients.prepared()[0]["decision"]), (old, "Not used"))

    def test_a_new_name_also_counts_for_the_client(self):
        person = self.row("people")
        self.assertEqual(self.prepare(person_id=person["person_id"], detail="full_name", old="Rowan Ackerley", new="Rowan Ackerly").status_code, 200)
        self.sign_in("newbusiness").post("/prepared/1", data={"do": "confirm", "new": "Rowan Ackerly"})
        self.assertEqual((self.row()["client_name"], self.row("people")["full_name"]), ("Rowan Ackerly", "Rowan Ackerly"))

    def test_a_line_that_is_no_line_is_refused(self):
        for body in ("no", "[]"):
            self.assertEqual(self.tool.post(f"/link/new-clients/{ROWAN}/status", content=body).status_code, 400)
        self.assertEqual(self.post("something").status_code, 404)

    def test_a_prepared_change_has_the_number_by_which_the_part_knows_it_again(self):
        """The part closes its own question only when it finds this number with a decision."""
        for contact, person, detail, old, new, number in (("C1", None, "phone", self.row()["phone"], "07700 900477", f"C1:{ROWAN}:phone"), ("C1", f"{ROWAN}-1", "address", self.row("people")["address"], "1 New Road", f"C1:{ROWAN}-1:address")):
            self.assertEqual(self.post("prepared-changes", application_id="AP-0001", contact_id=contact, person_id=person, detail=detail, old=old, new=new).status_code, 200)
            one = self.tool.get(f"/link/new-clients/{ROWAN}").json()["prepared_changes"][-1]
            self.assertEqual((one["change_id"], one["person_id"], one["decision"]), (number, person, None))

    def test_the_part_never_stands_in_the_record_with_a_key(self):
        self.open_it()
        said = json.dumps([dict(row) for row in self.parts.log.all()], default=str)
        self.assertNotIn(self.section.crm_key, said)
        self.assertNotIn(self.section.key, said)
        self.assertIn("New clients", said)


class Emails(SectionTest):
    """S7: an email of a possible client goes to the section, and the CRM handles only what is its own."""
    def setUp(self):
        super().setUp()
        self.parts.asker.model.send = RightNotes()
        self.section.away = False

    def email(self, number):
        """The practice email from a client whose account is not open yet."""
        client = re.search(r"FW\d+", str(NOTES[number]))[0]
        with self.parts.database.change() as db:
            db.execute("UPDATE clients SET status = 'Not open yet' WHERE client_id = ?", (client,))
        self.parts.intake.add(f"{number}.eml", as_email(number), "service", "2027-01-04T09:00:00", str)
        self.parts.intake.read_next()
        return client, self.parts.intake.all()[0]

    def test_a_plain_email_is_in_the_record_at_once_and_nobody_confirms_it(self):
        client, item = self.email("N12")
        self.assertEqual((item["state"], item["client_id"]), (saving.SAVED, client))
        entry = self.tool.get(f"/link/new-clients/{client}").json()["contacts"][-1]
        self.assertEqual((entry["how"], entry["direction"], entry["files_waiting"], entry["files_held"], entry["already_held"], entry["added_item"]), ("Email", "From client", 0, 0, [], item["id"]))
        self.assertTrue(entry["what_was_said"])
        self.assertFalse([row for row in self.parts.database.rows("tasks") if row["_item"] == item["id"]])
        self.assertNotIn("N12.eml", self.sign_in("newbusiness").get("/check").text)
        self.assertEqual(self.sign_in("newbusiness").get(f"/added/{item['id']}").status_code, 200)

    def test_an_email_with_a_sign_of_danger_still_waits_for_a_person(self):
        _, item = self.email("N20")
        self.assertEqual(item["state"], saving.CHECK)
        self.assertIn("call 999", self.sign_in("teamleader").get("/tasks").text)


class AskBox(SectionTest):
    """S8: questions about applications. Each person gets what the part gives for them."""
    QUESTION = "Which applications are waiting for the client?"

    def setUp(self):
        super().setUp()
        self.section.answers["clients"] = {"clients": [{"client_id": ROWAN, "application_id": "AP-0001", "status": "Waiting for the client", "received_on": "2026-12-20", "missing": ["Photo ID of Rowan Ackerley"], "can_be_undone": False}]}

    def rows(self, name):
        return self.parts.records.find("applications", access.of(self.parts.staff.get(name)))

    def test_new_business_sees_the_stage_and_others_only_the_simple_status(self):
        self.assertEqual([(row["status"], row["missing"]) for row in self.rows("newbusiness")], [("Waiting for the client", "Photo ID of Rowan Ackerley")])
        self.assertEqual([row["status"] for row in self.rows("service")], ["Application in progress"])
        with self.assertRaises(Hidden):
            self.rows("payments")

    def test_the_part_is_asked_for_this_person(self):
        self.rows("service")
        self.assertIn(("GET", "/new-clients-link/clients", "service"), [one[:3] for one in self.section.sent])

    def test_a_question_finds_the_client_and_the_line_about_the_stage(self):
        self.parts.asker.model.send = PretendModel({self.QUESTION: plan("Application", ("Stage", "is", "Waiting for the client"))}, sentence="")
        page = unescape(self.ask_and_search(self.sign_in("newbusiness"), self.QUESTION).text)
        self.assertIn("AP-0001", page)
        self.assertIn("Photo ID of Rowan Ackerley", page)

    def test_an_answer_without_the_part_says_so(self):
        self.section.away = True
        self.parts.asker.model.send = PretendModel({self.QUESTION: plan("Application", ("Stage", "is", "Waiting for the client"))}, sentence="")
        self.assertIn(say("applications_not_open"), unescape(self.ask_and_search(self.sign_in("newbusiness"), self.QUESTION).text))


class NotStartedYet(SectionTest):
    """The part starts an application a moment after the client is in the CRM."""
    def test_a_client_without_an_application_is_not_counted_as_one(self):
        self.section.answers["clients"] = {"clients": [{"client_id": "FW3001", "application_id": None, "status": None, "received_on": None, "missing": None, "can_be_undone": True}]}
        self.assertEqual(section.Applications(self.parts).ask("newbusiness"), [])

    def test_the_data_of_one_person_can_be_collected_without_an_application(self):
        real = self.section.send
        self.section.send = lambda method, address, *more, **also: section.Reply(404, {}, b"") if "/copy/" in address else real(method, address, *more, **also)
        officer = self.sign_in("dpo")
        self.assertEqual(officer.post(f"/one-person/{ROWAN}", data={"person": f"{ROWAN}-1"}).headers["content-type"], "application/pdf")
        self.section.send, self.section.away = real, True
        self.assertIn(say("new_clients_not_reached"), unescape(officer.post(f"/one-person/{ROWAN}", data={"person": f"{ROWAN}-1"}).text))


class Undo(SectionTest):
    """S7, CHG-06."""
    def undo(self):
        browser = self.sign_in("newbusiness")
        return unescape(browser.post(f"/added/{self.parts.intake.all()[0]['id']}/undo", data={"why": "Another reason"}).text)

    def test_a_new_client_is_undone_only_until_the_checks_have_started(self):
        self.sign_in("newbusiness").post("/new-clients/new", data=IMOGEN)
        self.section.started.add("FW3001")
        self.assertIn(say("checks_have_started"), self.undo())
        self.section.started.clear()
        self.section.away = True
        self.assertIn(say("new_clients_not_reached"), self.undo())
        self.assertEqual(len(self.parts.database.rows("clients")), 41)
        self.section.away = False
        self.undo()
        self.assertEqual(len(self.parts.database.rows("clients")), 40)

    def test_the_answer_of_the_part_decides(self):
        self.assertIs(self.section.can_be_undone(ROWAN, "newbusiness"), True)
        self.section.started.add(ROWAN)
        self.assertIs(self.section.can_be_undone(ROWAN, "newbusiness"), False)
        self.section.away = True
        self.assertIsNone(self.section.can_be_undone(ROWAN, "newbusiness"))


class ScannedForm(SavingTest, SectionTest):
    """A person opens a scanned form once: the CRM and the part ask on the same page, with one click."""
    ASKED = [{"key": "first_amount", "name": "First payment", "readings": ["5000", "6000"], "choices": None, "picture": "/new-clients/form/17/first_amount"},
             {"key": "signed", "name": "Signed", "readings": ["Yes"], "choices": ["Yes", "No"], "picture": "https://elsewhere.example/x.png"}]

    def setUp(self):
        super().setUp()
        as_in_version_1 = mock.patch.object(saving, "PICTURES_ALONE", False)
        as_in_version_1.start()
        self.addCleanup(as_in_version_1.stop)

    def scan(self, ready=True):
        number = self.arrive("P01", change=lambda reading: reading.update(is_picture=True))
        self.assertEqual(self.item(number)["state"], saving.CHECK)
        self.section.answers[f"form/{number}"] = {"ready": ready, "values": self.ASKED if ready else []}
        return number

    def test_the_part_gets_only_scanned_forms_that_wait(self):
        self.arrive("P16")
        number = self.scan()
        [one] = self.tool.get("/link/new-clients-forms").json()["forms"]
        self.assertEqual((one["form_id"], one["client_type"], bool(one["product"])), (str(number), "Individual", True))
        self.assertEqual(self.tool.get(f"/link/new-clients-forms/{number}").content, self.parts.intake.place_of(self.item(number)["file"]).read_bytes())
        for wrong in ("99", "x", str(number - 1)):
            self.assertEqual(self.tool.get(f"/link/new-clients-forms/{wrong}").status_code, 404, wrong)
        for address in ("/link/new-clients-forms", f"/link/new-clients-forms/{number}"):
            self.assertEqual(self.browser().get(address).status_code, 401)
        self.one_click(number, "newbusiness", rest_first_amount="5000")
        self.assertEqual(self.tool.get("/link/new-clients-forms").json(), {"forms": []})
        self.assertEqual(self.tool.get(f"/link/new-clients-forms/{number}").status_code, 404)

    def test_new_business_sees_both_parts_and_nobody_else_does(self):
        number = self.scan()
        page = unescape(self.sign_in("newbusiness").get(f"/added/{number}").text)
        self.assertIn("Read: 5000 or 6000", page)
        self.assertIn('name="rest|first_amount" value=""', page)
        self.assertIn("<option selected>Yes</option>", page[page.index('name="rest|signed"'):])
        self.assertIn('src="/new-clients/form/17/first_amount"', page)
        self.assertNotIn("elsewhere.example", page)
        self.assertNotIn("First payment", self.sign_in("teamleader").get(f"/added/{number}").text)

    def test_one_click_confirms_both(self):
        number = self.scan()
        self.one_click(number, "newbusiness", rest_first_amount="5000")
        sent = [json.loads(one[3]) for one in self.section.sent if one[:3] == ("POST", f"/new-clients-link/form/{number}", "newbusiness")]
        self.assertEqual([one["values"] for one in sent], [{"first_amount": "5000", "signed": "Yes"}])
        self.assertEqual(self.item(number)["client_id"], "FW3001")

    def test_an_open_box_is_never_confirmed_by_passing_over_it(self):
        number = self.scan()
        page = unescape(self.one_click(number, "newbusiness").text)
        self.assertIn(say("rest_of_form_open"), page)
        self.assertEqual(self.item(number)["state"], saving.CHECK)
        self.assertEqual([one for one in self.section.sent if one[0] == "POST"], [])
        self.one_click(number, "newbusiness", **{"empty_first_amount": "Yes"})
        [sent] = [json.loads(one[3]) for one in self.section.sent if one[0] == "POST"]
        self.assertEqual(sent["values"], {"first_amount": "", "signed": "Yes"})
        self.assertEqual(self.item(number)["client_id"], "FW3001")

    def test_a_problem_of_the_part_saves_nothing_and_keeps_what_was_typed(self):
        number = self.scan()
        real = self.section.send
        self.section.send = lambda method, *more, **also: section.Reply(422, {}, b'{"problem": "This amount is not possible."}') if method == "POST" else real(method, *more, **also)
        page = unescape(self.one_click(number, "newbusiness", rest_first_amount="7777").text)
        self.assertIn("This amount is not possible.", page)
        self.assertIn('value="7777"', page)
        self.assertEqual(self.item(number)["state"], saving.CHECK)

    def test_without_the_part_the_form_can_be_confirmed_and_the_rest_follows(self):
        number = self.scan(ready=False)
        self.assertIn(say("rest_of_form_follows"), unescape(self.sign_in("newbusiness").get(f"/added/{number}").text))
        self.section.away = True
        self.one_click(number, "newbusiness")
        self.assertEqual(self.item(number)["client_id"], "FW3001")

    def test_the_part_may_ask_the_crm_while_it_answers(self):
        """The thread that serves all pages never waits for the part. Otherwise both would wait for each other."""
        number, loops, real = self.scan(), [], self.section.send

        def send(*given, **also):
            try:
                loops.append(asyncio.get_running_loop())
            except RuntimeError:
                pass
            return real(*given, **also)
        self.section.send = send
        self.one_click(number, "newbusiness", **{"value_|amount": "", "value_|client_name": ""})
        self.assertEqual(self.item(number)["state"], saving.CHECK)  # so the page was made again, with the boxes of the part
        self.assertEqual(loops, [])


if __name__ == "__main__":
    unittest.main()
