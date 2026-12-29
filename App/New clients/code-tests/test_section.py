"""The part behind the section "New clients" of the CRM: the key, the person that the CRM names, and pages that fit into its frame."""
import os
import re
import unittest
from unittest import mock
from urllib.parse import unquote

from fastapi.testclient import TestClient
from helpers import AppTest

from app import section, steps

KEY = "k" * 32
ALL = "/new-clients", "/new-clients/please-check", "/new-clients/messages"


class SectionTest(AppTest):
    def setUp(self):
        super().setUp()
        steps.run_once(self.parts)
        self.behind = section.create(KEY, self.parts)

    def crm(self, name=None, key=KEY):
        """The CRM, which passes on what this person opens."""
        headers = {"X-Section-Key": key} | ({"X-Person": name} if name else {})
        return TestClient(self.behind, headers={one: value for one, value in headers.items() if value}, follow_redirects=False)


class TheKey(SectionTest):
    def test_without_the_right_key_nothing_comes_back(self):
        for key in ("", "wrong", KEY[:-1], KEY + "k", "é"):
            for address in (*ALL, "/new-clients/static/new-clients.css", "/new-clients-link/ready", "/applications", "/"):
                answer = TestClient(self.behind, headers={"X-Section-Key": key.encode("latin-1"), "X-Person": "newbusiness"}).get(address)
                self.assertEqual((answer.status_code, answer.text), (403, section.LOCKED), (key, address))

    def test_the_part_does_not_start_without_a_long_key(self):
        for given in ({}, {section.KEY_NAME: "short"}):
            with mock.patch.dict(os.environ, given, clear=True), mock.patch("uvicorn.run") as run:
                self.assertRaises(SystemExit, section.serve)
                run.assert_not_called()

    def test_the_keys_are_taken_out_of_the_environment(self):
        with mock.patch.dict(os.environ, {section.KEY_NAME: KEY}, clear=True), mock.patch("uvicorn.run") as run, mock.patch.object(section, "FOLDER", self.folder), mock.patch("threading.Thread"):
            section.serve()
            self.assertNotIn(section.KEY_NAME, os.environ)
        self.assertEqual((run.call_args.kwargs["host"], run.call_args.kwargs["port"]), ("127.0.0.1", 8004))

    def test_the_crm_can_give_another_port(self):
        """On the owner's laptop the earlier onboarding tool is open at 8004."""
        with mock.patch.dict(os.environ, {section.KEY_NAME: KEY, "NEW_CLIENTS_PORT": "8014"}, clear=True), mock.patch("uvicorn.run") as run, mock.patch.object(section, "FOLDER", self.folder), mock.patch("threading.Thread"):
            section.serve()
        self.assertEqual((run.call_args.kwargs["host"], run.call_args.kwargs["port"]), ("127.0.0.1", 8014))

    def test_a_port_that_is_none_is_a_mistake(self):
        for port in "x", "0", "70000", "-8014", " ", "²":
            with self.subTest(port), mock.patch.dict(os.environ, {section.KEY_NAME: KEY, "NEW_CLIENTS_PORT": port}, clear=True), mock.patch("uvicorn.run") as run:
                self.assertRaises(SystemExit, section.serve)
                run.assert_not_called()


class ThePerson(SectionTest):
    def test_nobody_a_closed_account_and_an_unknown_name_open_nothing(self):
        for name in (None, "leaver", "nobody", "Newbusiness"):
            for address in ALL:
                answer = self.crm(name).get(address)
                self.assertEqual((answer.status_code, answer.text), (403, section.LOCKED), (name, address))

    def test_a_job_without_applications_reads_the_words_of_the_crm(self):
        for name in ("analyst", "marketing", "admin", "payments", "headfinance"):
            answer = self.crm(name).get("/new-clients")
            self.assertEqual(answer.status_code, 403, name)
            self.assertIn("Client records are not open to your team.", answer.text)
            self.assertNotRegex(answer.text, "Rowan|AML|AP-0001")

    def test_the_role_is_checked_again_for_every_page(self):
        for address in ("/new-clients/please-check", "/new-clients/messages", "/new-clients/tests", "/new-clients/record", "/new-clients/done-by-the-ai", "/new-clients/applications/AP-0001/write"):
            self.assertEqual(self.crm("service").get(address).status_code, 404, address)

    def test_a_new_job_or_a_closed_account_counts_at_once(self):
        crm = self.crm("newbusiness")
        self.assertEqual(crm.get("/new-clients").status_code, 200)
        self.parts.staff.rows = lambda: [("newbusiness", "Somebody", "New Business adviser", "New Business", "Closed")]
        self.assertEqual(crm.get("/new-clients").status_code, 403)


class TheRestOfAForm(SectionTest):
    def test_the_picture_has_an_address_in_the_section(self):
        found = [dict(key="option", picture="/form/17/option"), dict(key="first_amount", picture=None)]
        with mock.patch("app.early.values", return_value=found):
            answer = self.crm("newbusiness").get("/new-clients-link/form/17").json()
        self.assertEqual([one["picture"] for one in answer["values"]], ["/new-clients/form/17/option", None])


class ThePages(SectionTest):
    def test_a_page_is_only_what_stands_inside_main(self):
        answer = self.crm("newbusiness").get("/new-clients/applications/AP-0001")
        self.assertEqual((answer.status_code, answer.headers["content-type"], answer.headers["cache-control"]), (200, "text/html; charset=utf-8", "no-store"))
        self.assertNotRegex(answer.text, "<html|<head|<body|<main|<header|<script|<style|Sign out| style=")
        self.assertEqual(answer.text.count("<h1>"), 1)
        self.assertEqual((unquote(answer.headers["x-section-title"]), answer.headers["x-section-place"]), ("Rowan Ackerley", "New clients"))
        self.assertIn('<a href="/clients/FW1016">FW1016</a>', answer.text)  # the page of the client in the CRM

    def test_a_title_with_other_letters_fits_into_a_header(self):
        client = self.parts.crm.client("FW1016")["client"]
        self.parts.crm.change("FW1016", client=client | {"client_name": "Zoë & Søn\r\nX-Evil: 1"})
        answer = self.crm("newbusiness").get("/new-clients/applications/AP-0001")
        self.assertEqual(unquote(answer.headers["x-section-title"]), "Zoë & Søn\r\nX-Evil: 1")
        self.assertNotIn("x-evil", answer.headers)

    def test_every_address_leads_to_the_section_or_to_a_page_of_the_crm(self):
        opened, waiting = set(), ["/new-clients"]
        while waiting:
            address = waiting.pop()
            opened.add(address)
            answer = self.crm("headnewbusiness").get(address)
            self.assertEqual(answer.status_code, 200, address)
            if not answer.headers["content-type"].startswith("text/html"):
                continue
            for link in re.findall(r'(?:href|action|src)="([^"]*)"', answer.text):
                self.assertRegex(link, r"^/(new-clients([/?]|$)|check$|tasks$|clients/FW\d+$)", address)
            waiting += [one for one in re.findall(r'href="(/new-clients[^"]*)"', answer.text) if one not in opened and one not in waiting]
        self.assertGreater(len(opened), 6)

    def test_each_page_names_its_line_in_the_menu(self):
        for name, address, place in (("newbusiness", "/new-clients/please-check", "Please check"), ("newbusiness", "/new-clients/messages", "New clients"), ("headnewbusiness", "/new-clients/done-by-the-ai", "Added by the AI"),
                                     ("headcompliance", "/new-clients/record", "Record"), ("headnewbusiness", "/new-clients/tests", "Tests"), ("headnewbusiness", "/new-clients/tests/copy", "Tests")):
            self.assertEqual(self.crm(name).get(address).headers["x-section-place"], place, address)

    def test_a_click_leads_back_into_the_section(self):
        answer = self.crm("newbusiness").post("/new-clients/applications/AP-0001/write", data={"words": "We can call you on Monday."})
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/new-clients/applications/AP-0001"))

    def test_the_address_of_a_client_leads_to_the_application(self):
        self.assertEqual(self.crm("newbusiness").get("/new-clients/client/FW1016").headers["location"], "/new-clients/applications/AP-0001")
        self.assertEqual(self.crm("newbusiness").get("/new-clients/client/FW1001").status_code, 404)

    def test_what_belonged_to_the_tool_alone_is_gone(self):
        for name in ("newbusiness", "mlro", "senioraml"):
            for address in ("/sign-in", "/sign-out", "/set-up", "/reserved-entries", "/new-clients/sign-in", "/new-clients/set-up", "/new-clients/reserved-entries", "/applications", "/new-clientsx"):
                self.assertEqual(self.crm(name).get(address).status_code, 404, (name, address))

    def test_every_page_says_that_the_approval_is_a_practice_answer(self):
        for address in ("/new-clients", "/new-clients/applications/AP-0001", "/new-clients/please-check"):
            self.assertIn("prepared practice answers", self.crm("newbusiness").get(address).text)

    def test_the_look_needs_the_key_and_no_person(self):
        answer = self.crm().get("/new-clients/static/new-clients.css")
        self.assertEqual((answer.status_code, answer.headers["content-type"].partition(";")[0]), (200, "text/css"))

    def test_a_refusal_and_a_break_are_pages_too(self):
        answer = self.crm("newbusiness").get("/new-clients/applications/AP-9999")
        self.assertEqual((answer.status_code, answer.headers["x-section-title"]), (404, "Not%20found"))
        self.assertIn("<h1>Not found</h1>", answer.text)


if __name__ == "__main__":
    unittest.main()
