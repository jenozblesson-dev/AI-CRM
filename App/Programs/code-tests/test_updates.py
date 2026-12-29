"""The updates from the complaints agent and the client portal."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from helpers import AppTest

from app import updates

KEY = "made-new-for-this-test"
CLIENT, ROWAN = "FW1018", "FW1016"


def complaint(number, text="Complaint received", client=CLIENT, day="2027-01-04", **more):
    return {"number": number, "client": client, "complaint": "CMP-0007", "day": day, "update": text} | more


def portal(number, text="Registered for the portal", client=CLIENT, day="2027-01-04", reference=""):
    return {"number": number, "client": client, "day": day, "update": text, "reference": reference}


class UpdatesTest(AppTest):
    def setUp(self):
        super().setUp()
        self.set_up()
        self.lists, self.asked, test = {"complaints": [], "portal": []}, [], self

        class Tool(BaseHTTPRequestHandler):
            def do_GET(self):
                tool, _, after = self.path[1:].partition("/link/updates?after=")
                test.asked.append((tool, int(after)))
                right = self.headers["Authorization"] == f"Bearer {KEY}"
                self.send_response(200 if right else 401)
                self.end_headers()
                self.wfile.write(json.dumps({"updates": [one for one in test.lists[tool] if type(one["number"]) is not int or one["number"] > int(after)]} if right else {"error": "no key"}).encode())

            def log_message(self, *_):
                pass
        server = HTTPServer(("127.0.0.1", 0), Tool)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.updates = self.parts.updates
        self.updates.keys = {"complaints": KEY, "portal": KEY}
        self.updates.places = {tool: f"http://127.0.0.1:{server.server_port}/{tool}" for tool in self.lists}

    def page(self, name="service", client=CLIENT, show=""):
        return self.sign_in(name).get(f"/clients/{client}?part=activities{show}").text


class Reading(UpdatesTest):
    def test_each_update_comes_once_and_only_the_later_ones_are_asked_for(self):
        self.lists["complaints"] = [complaint(3), complaint(4, "Acknowledgement sent")]
        self.updates.read_all()
        self.updates.read_all()
        self.lists["complaints"].append(complaint(9, "Final letter sent"))
        self.updates.read_all()
        self.assertEqual([one["words"] for one in self.updates.of(CLIENT)], ["Final letter sent", "Acknowledgement sent", "Complaint received"])
        self.assertEqual([after for tool, after in self.asked if tool == "complaints"], [0, 4, 4])

    def test_a_closed_tool_or_a_wrong_key_loses_nothing(self):
        self.lists["complaints"] = [complaint(1)]
        self.updates.keys["complaints"] = "wrong"
        self.updates.read_all()
        place, self.updates.places["complaints"] = self.updates.places["complaints"], "http://127.0.0.1:1"
        self.updates.keys["complaints"] = KEY
        self.updates.read_all()
        self.assertEqual(self.updates.of(CLIENT), [])
        self.updates.places["complaints"] = place
        self.updates.read_all()
        self.assertEqual(len(self.updates.of(CLIENT)), 1)

    def test_without_a_key_nothing_is_asked(self):
        self.updates.keys = {}
        self.updates.read_all()
        self.assertEqual(self.asked, [])

    def test_anything_but_the_fixed_form_is_refused_as_a_whole(self):
        for wrong in (complaint(2, "The client gets 200 pounds"), complaint(2, outcome="Upheld"), complaint(2, day="soon"), complaint(2, complaint="Daniel said"), complaint("2"), complaint(1)):
            with self.subTest(wrong=wrong), self.assertLogs(level="WARNING") as log:
                self.lists["complaints"] = [complaint(1), wrong]
                self.updates.read_all()
                self.assertEqual(self.updates.of(CLIENT), [])
                self.assertNotIn("200 pounds", "".join(log.output))

    def test_an_unknown_client_and_an_application_are_passed_over(self):
        self.lists["portal"] = [portal(1, client="FW9999"), portal(2, "Applied on the portal", client="", reference="AP-0004"), portal(3, "Asked for money on the portal", reference="W022")]
        self.updates.read_all()
        self.assertEqual([(one["words"], one["about"]) for one in self.updates.of(CLIENT)], [("Asked for money on the portal", "W022")])
        self.updates.read_all()
        self.assertEqual(self.asked[-1], ("portal", 3))

    def test_no_task_no_contact_and_no_new_key_in_the_file(self):
        before = {part: len(self.parts.database.rows(part)) for part in self.parts.database.fields.parts}
        self.lists["portal"] = [portal(1)]
        self.updates.read_all()
        self.assertEqual({part: len(self.parts.database.rows(part)) for part in before}, before)
        self.assertNotIn(KEY.encode(), self.parts.database.file.read_bytes())


class Showing(UpdatesTest):
    def setUp(self):
        super().setUp()
        self.lists = self.lists | {"complaints": [complaint(1), complaint(2, "Final letter sent")], "portal": [portal(1), portal(2, client=ROWAN)]}
        self.updates.read_all()

    def test_the_history_shows_the_step_the_number_and_the_tool(self):
        for name in ("service", "teamleader"):
            text = self.page(name)
            for words in ("Final letter sent", "CMP-0007", "From the complaints agent", "Registered for the portal", "From the client portal"):
                self.assertIn(words, text, name)

    def test_only_the_jobs_that_may_know_a_step_see_it(self):
        for name in ("newbusiness", "mlro", "senioraml", "dpo", "handler1"):
            if name in self.passwords:
                self.assertNotIn("Final letter sent", self.page(name), name)
        self.assertNotIn("Registered for the portal", self.page("payments"))
        self.assertNotIn("Final letter sent", self.page("payments"))

    def test_a_possible_client_shows_them_only_to_the_teams_of_the_application(self):
        self.assertIn("Registered for the portal", self.page("newbusiness", ROWAN))
        self.assertNotIn("Registered for the portal", self.page("service", ROWAN))

    def test_the_data_of_one_person_holds_them_too(self):
        person = next(row["person_id"] for row in self.parts.database.rows("people") if row["client_id"] == CLIENT)
        self.assertNotIn("Final letter sent", self.page("dpo"))
        found = self.sign_in("dpo").post(f"/one-person/{CLIENT}", data={"person": person})
        from io import BytesIO

        from pypdf import PdfReader
        text = " ".join(page.extract_text() for page in PdfReader(BytesIO(found.content)).pages)
        self.assertIn("4 January 2027: Final letter sent, CMP-0007. From the complaints agent", " ".join(text.split()))

    def test_they_have_a_filter_of_their_own(self):
        text = self.page(show="&show=Other tools")
        lines = text.split('id="lines"')[1].split("<aside")[0]
        self.assertIn("Final letter sent", lines)
        self.assertEqual(lines.count("<article"), 3)


if __name__ == "__main__":
    unittest.main()
