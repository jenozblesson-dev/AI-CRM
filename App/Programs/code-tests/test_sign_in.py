"""Signing in follows the same rules as in Projects 1 to 3."""
import re
import unittest

from easy_passwords import make_easy
from helpers import AppTest

from app.rules import value
from app.texts import say

SIGNED_IN = "Sign out"


class SignInTest(AppTest):
    def test_every_account_in_the_staff_list_can_sign_in_except_the_closed_one(self):
        self.set_up()
        self.assertEqual(set(self.passwords), {row[0] for row in self.parts.staff_list})
        for name, _, _, _, status in self.parts.staff_list:
            page = self.browser().post("/sign-in", data={"name": name, "password": self.passwords[name]}).text
            with self.subTest(name):
                self.assertEqual(SIGNED_IN in page, status == "Active")
                self.assertEqual(say("sign_in_refused") in page, status != "Active")

    def test_the_message_does_not_say_what_was_wrong(self):
        self.set_up()
        wrong = [("leaver", self.passwords["leaver"]), ("service", "wrong"), ("nobody", "wrong"), ("", "")]
        pages = {self.browser().post("/sign-in", data={"name": n, "password": p}).text for n, p in wrong}
        self.assertEqual(len(pages), 1)
        self.assertIn("The sign-in name or password is not correct.", pages.pop())

    def test_the_page_is_the_one_that_all_tools_share(self):
        """The owner's choice of 29 December 2026: the tool's name, nothing about who the page is for, and only the styles of this page."""
        self.set_up()
        first, wrong = self.browser().get("/sign-in").text, self.browser().post("/sign-in", data={"name": "service", "password": "wrong"}).text
        self.assertIn("<h1>CRM</h1>", first)
        self.assertEqual(re.findall(r'href="([^"]+\.css)"', first), ["/static/sign-in.css"])
        # The owner chose this headline on 29 December 2026. It says what the tool is for, and not who the page is for
        headline = "<h2>Every client, call and paper in one place</h2>"
        self.assertEqual(first.count(headline), 1)
        self.assertNotRegex(first.replace(headline, ""), "(?i)staff|client")
        self.assertNotIn('role="alert"', first)
        self.assertIn(f'<p class="wrong" role="alert">{say("sign_in_refused")}</p>', wrong)
        for file in re.findall(r'(?:href|src)="(/static/[^"]+)"', first):
            self.assertEqual(self.browser().get(file).status_code, 200, file)

    def test_nothing_opens_without_signing_in(self):
        self.set_up()
        for address in ("/", "/clients", "/clients/FW1001", "/papers/D2001"):
            answer = self.browser().get(address, follow_redirects=False)
            self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/sign-in"), address)

    def test_wrong_passwords_lock_the_account_for_a_while(self):
        self.set_up()
        right = {"name": "service", "password": self.passwords["service"]}
        for _ in range(value("wrong_passwords")):
            self.browser().post("/sign-in", data=right | {"password": "wrong"})
        self.assertIn(say("sign_in_refused"), self.browser().post("/sign-in", data=right).text)
        self.now += value("locked_minutes") * 60 - 1
        self.assertIn(say("sign_in_refused"), self.browser().post("/sign-in", data=right).text)
        self.now += 2
        self.assertIn(SIGNED_IN, self.browser().post("/sign-in", data=right).text)

    def test_a_time_without_activity_signs_the_person_out(self):
        browser = self.sign_in("service")
        self.now += value("signed_out_minutes") * 60
        self.assertIn(SIGNED_IN, browser.get("/").text)
        self.now += value("signed_out_minutes") * 60 + 1
        self.assertNotIn(SIGNED_IN, browser.get("/").text)

    def test_sign_out_ends_it_at_once(self):
        browser = self.sign_in("service")
        browser.post("/sign-out")
        self.assertNotIn(SIGNED_IN, browser.get("/clients").text)

    def test_passwords_are_shown_once_and_no_file_holds_one(self):
        self.set_up()
        self.assertNotIn("<code>", self.browser().post("/set-up").text)
        files = [file.read_bytes() for file in self.folder.rglob("*") if file.is_file()]
        self.assertGreaterEqual(len(files), 2)
        for name, password in self.passwords.items():
            self.assertFalse(any(password.encode() in file for file in files), name)

    def test_easy_passwords_for_the_made_up_accounts(self):
        """The owner's choice for all four apps. A closed account still cannot sign in."""
        for _ in range(2):  # without accounts, and with them
            self.assertEqual(len(make_easy(self.parts)), len(self.parts.staff_list))
            self.assertEqual(self.parts.staff.sign_in("service", "service")["name"], "service")
        self.assertIsNone(self.parts.staff.sign_in("leaver", "leaver"))


if __name__ == "__main__":
    unittest.main()
