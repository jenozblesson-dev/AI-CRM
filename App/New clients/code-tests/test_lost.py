"""A client that the CRM does not know any more, for example after an older copy of the CRM's data was put back."""
import html
import shutil
import unittest

from fastapi.testclient import TestClient
from test_opening import WithTheAmlTeam
from test_section import KEY

from app import crm, section, steps

LISTS = "/", "/applications", "/please-check", "/messages", "/done-by-the-ai", "/record"


class LostClient(WithTheAmlTeam):
    def setUp(self):
        super().setUp()
        self.case(16)  # waits for a person
        self.case(9)
        shutil.move(self.parts.crm.folder / "FW3016", self.folder.parent / "away")

    def test_all_lists_still_open_and_name_what_is_lost(self):
        for name in "newbusiness", "headnewbusiness", "service", "headcompliance":
            browser = self.sign_in(name)
            for path in LISTS:
                with self.subTest(name=name, path=path):
                    self.assertLess(browser.get(path).status_code, 500)
        page = html.unescape(self.sign_in("newbusiness").get("/applications").text)
        self.assertIn("Jago Rosewarne", page)
        self.assertIn("The CRM doesn't know this client any more: FW3016 (AP-0002).", page)

    def test_the_crm_still_gets_its_answers(self):
        behind = TestClient(section.create(KEY, self.parts), headers={"X-Section-Key": KEY, "X-Person": "newbusiness"})
        for path in "tasks", "clients":
            answer = behind.get(f"/new-clients-link/{path}")
            self.assertEqual(answer.status_code, 200, path)
            self.assertNotIn("FW3016", answer.text)

    def test_the_rounds_go_on_with_the_others(self):
        with self.assertRaises(ExceptionGroup) as problem:  # the program notes it, and goes on
            steps.run_once(self.parts)
        self.assertEqual({type(one) for one in problem.exception.exceptions}, {crm.UnknownClient})
        self.assertEqual(self.application("AP-0003")["stage"], "Waiting for the client")

    def test_its_own_pages_say_that_there_is_nothing(self):
        self.assertEqual(self.sign_in("newbusiness").get("/applications/AP-0002").status_code, 404)


if __name__ == "__main__":
    unittest.main()
