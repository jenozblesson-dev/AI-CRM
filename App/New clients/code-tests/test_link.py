"""What the CRM asks this part for its own pages: the tasks of New Business, the simple status, the undo button and the copy for one person."""
import unittest

from test_section import SectionTest

from app import steps

EVERYONE = "newbusiness", "headnewbusiness", "service", "newjoiner", "teamleader", "clientcare", "handler1", "complaints", "headservice", "amlanalyst", "senioraml", "mlro", "headcompliance", "dpo", "analyst", "marketing", "admin", "payments", "headfinance"
HINT = r"(?i)\baml\b|money laundering|phone|pass number|suspic|being checked|ready to open|new business looks|needs new business|did not go ahead"


class Asked(SectionTest):
    def ask(self, name, what):
        answer = self.crm(name).get(f"/new-clients-link/{what}")
        self.assertEqual(answer.status_code, 200, (name, what, answer.text))
        return answer.json()


class ThisPart(Asked):
    def test_it_says_that_it_is_there_and_that_the_answers_are_practice(self):
        self.assertEqual(self.crm().get("/new-clients-link/ready").json(), {"ready": True, "practice": True})

    def test_the_questions_are_not_pages(self):
        for address in ("/new-clients/link/tasks", "/link/tasks", "/new-clients-link", "/new-clients-link/nothing", "/new-clients-link/applications"):
            self.assertEqual(self.crm("newbusiness").get(address).status_code, 404, address)

    def test_nobody_and_a_closed_account_get_no_answer(self):
        for name in (None, "leaver"):
            for what in ("tasks", "clients", "copy/FW1016", "form/FW1016"):
                self.assertEqual(self.crm(name).get(f"/new-clients-link/{what}").status_code, 403, (name, what))


class TheTasks(Asked):
    def setUp(self):
        super().setUp()
        self.add_practice_client(16)
        steps.run_once(self.parts)

    def test_only_new_business_gets_them(self):
        for name in EVERYONE:
            tasks = self.ask(name, "tasks")["tasks"]
            self.assertEqual(bool(tasks), name in ("newbusiness", "headnewbusiness"), name)

    def test_a_task_names_the_client_and_leads_to_the_decision(self):
        task = next(one for one in self.ask("newbusiness", "tasks")["tasks"] if one["application_id"] == "AP-0002")
        self.assertEqual(set(task), {"application_id", "client_id", "client_name", "words", "more", "late", "due_on", "address"})
        self.assertRegex(task["client_id"], "^FW30")
        self.assertEqual((task["late"], task["due_on"]), (False, None))
        self.assertRegex(task["address"], "^/new-clients/")
        self.assertEqual(self.crm("newbusiness").get(task["address"]).status_code, 200)

    def test_looking_at_them_is_no_view_of_an_application(self):
        before = self.crm("headcompliance").get("/new-clients/record").text.count("<tr>")
        self.ask("newbusiness", "tasks")
        self.assertEqual(self.crm("headcompliance").get("/new-clients/record").text.count("<tr>"), before + 1)  # the look at the record itself


class TheStatus(Asked):
    def test_others_read_one_status_and_no_reason(self):
        for stage, expected in (("New", "Application in progress"), ("Needs New Business", "Application in progress"), ("Being checked", "Application in progress"), ("Ready to open", "Application in progress"),
                                ("Waiting for the client", "Application in progress"), ("Open", "Client, open"), ("Closed", "Application closed")):
            with self.parts.database.change() as db:
                db.execute("UPDATE applications SET stage = ?", [stage])
            for name in ("service", "teamleader", "clientcare", "handler1", "complaints", "headcompliance"):
                [one] = self.ask(name, "clients")["clients"]
                self.assertEqual((one["client_id"], one["application_id"], one["status"]), ("FW1016", "AP-0001", expected), (name, stage))
                self.assertNotRegex(str(one), HINT)
            for name in ("newbusiness", "amlanalyst"):
                self.assertEqual(self.ask(name, "clients")["clients"][0]["status"], stage)

    def test_the_missing_papers_are_shown_only_until_the_checks_start(self):
        self.assertEqual(self.ask("service", "clients")["clients"][0]["missing"], ["Photo ID of Rowan Ackerley", "Proof of address of Rowan Ackerley"])
        self.assertGreater(len(self.ask("newbusiness", "clients")["clients"][0]["missing"]), 2)
        with self.parts.database.change() as db:
            self.parts.database.add_inside(db, "hand_overs", application_id="AP-0001", handed_on="2027-01-04", handed_papers="", handed_data="")
        self.assertIsNone(self.ask("service", "clients")["clients"][0]["missing"])
        self.assertIsInstance(self.ask("newbusiness", "clients")["clients"][0]["missing"], list)

    def test_who_may_not_see_clients_gets_none(self):
        for name in ("analyst", "marketing", "admin", "payments", "headfinance"):
            self.assertEqual(self.ask(name, "clients"), {"clients": []})

    def test_the_data_protection_officer_asks_for_one_client(self):
        self.assertEqual(self.ask("dpo", "clients"), {"clients": []})
        self.assertEqual([one["client_id"] for one in self.ask("dpo", "clients?client_id=FW1016")["clients"]], ["FW1016"])

    def test_a_client_can_be_undone_only_until_the_application_started(self):
        client_id, scan = self.add_practice_client(1), self.add_practice_client(16, confirmed=False)
        for name in ("newbusiness", "service"):
            rows = {one["client_id"]: one for one in self.ask(name, "clients")["clients"]}
            self.assertEqual({key: one["can_be_undone"] for key, one in rows.items()}, {"FW1016": False, client_id: True, scan: True})
            self.assertEqual((rows[scan]["application_id"], rows[scan]["received_on"], rows[scan]["missing"]), (None, None, None))
            self.assertEqual(rows[scan]["status"], {"newbusiness": "New", "service": "Application in progress"}[name])
        steps.run_once(self.parts)
        self.assertEqual({one["client_id"]: one["can_be_undone"] for one in self.ask("newbusiness", "clients")["clients"]}, {"FW1016": False, client_id: False, scan: True})
        self.assertEqual([one["client_id"] for one in self.ask("dpo", f"clients?client_id={scan}")["clients"]], [scan])


class TheCopy(Asked):
    def test_only_the_data_protection_officer_gets_it(self):
        for name in EVERYONE:
            self.assertEqual(self.crm(name).get("/new-clients-link/copy/FW1016").status_code, 200 if name == "dpo" else 404, name)

    def test_it_has_the_application_and_never_the_checks(self):
        copy = self.ask("dpo", "copy/FW1016")
        self.assertIn("ask the MLRO", copy["first"])
        self.assertEqual(copy["parts"][0]["name"], "Application")
        self.assertIn(["Status", "Application in progress"], copy["parts"][0]["rows"])
        self.assertNotRegex(str(copy["parts"]), HINT)
        self.assertEqual(self.crm("dpo").get("/new-clients-link/copy/FW1001").status_code, 404)

    def test_it_is_in_the_record(self):
        self.ask("dpo", "copy/FW1016")
        self.assertIn("Made a copy of the data for one person", self.crm("headcompliance").get("/new-clients/record").text)


if __name__ == "__main__":
    unittest.main()
