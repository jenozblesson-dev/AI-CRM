"""The joined test of all four real programs: the CRM, "New clients" (this tool), the policy admin system and the AML part. The AI models are pretend ones, and all data is made up. Only for the cloud.

    python code-tests/joined_four.py --crm "<a folder with Programs and what it needs>" --script "<the folder with crm_joined.py>" --admin "<a folder with Policy admin>" --aml "<a folder with AML agent>"

A paper goes into the CRM as a file. New Business confirms it there. People of the AML team decide on the pages of "AML reviews". The account comes from the policy admin system.
Everything runs in copies that are thrown away, without the hidden files.
"""
import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEFT_OUT = shutil.ignore_patterns("app-data", ".venv", "__pycache__", "final", "final-*", "final questions*", "expected-answers*", ".git", "*.zip")
FOLDERS = "Shared", "Company assistant", "AML agent", "Complaints agent", "Programs"
CHECKING, WAITING = "Being checked", "Waiting for the client"
WORDS_OF_THE_AML_TEAM = r"More papers needed|Phone the AML team|sanction|politic|match with|money laundering|suspicio|S-002|P-002|AML-\d"


class Hand:
    """What joined_hand.py does: the policy admin system, the AML part and the people there."""

    def __init__(self, admin, aml):
        self.program = subprocess.Popen([sys.executable, "-W", "ignore", str(HERE / "joined_hand.py"), str(admin), str(aml)], cwd=HERE.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self._answer()

    def _answer(self):
        given = json.loads(self.program.stdout.readline() or '{"failed": "the program ended"}')
        if "failed" in given:
            raise AssertionError(given["failed"])
        return given["gave"]

    def __getattr__(self, name):
        def ask(**more):
            self.program.stdin.write(json.dumps({"do": name} | more) + "\n")
            self.program.stdin.flush()
            return self._answer()
        return ask

    def end(self):
        self.program.stdin.close()
        self.program.wait(30)


hand = crm = None


class FourPrograms(unittest.TestCase):
    """One at a time, in this order."""

    @classmethod
    def setUpClass(cls):
        cls.browser = crm.who("newbusiness")

    def stage(self, client):
        return crm.stage(self.browser, client)

    def reaches(self, client, stage, most=60):
        crm.until(lambda: self.stage(client) == stage, most)
        self.assertEqual(self.stage(client), stage, crm.application(self.browser, client)[:1500])

    def comes_in(self, number):
        """The form and the papers go through the CRM, until the checks have the case."""
        client = crm.whole(self.browser, number)
        self.assertIsNotNone(client, number)
        self.reaches(client, CHECKING)
        self.assertEqual(hand.accounts(client=client), [])
        return client

    def opens(self, client):
        page = hand.decide(client=client, choice="approve")
        self.reaches(client, "Open")
        self.assertEqual([status for _, status in hand.accounts(client=client)], ["Waiting for the first money"], page[-800:])

    def status(self, client):
        return next(row["status"] for row in crm.parts.database.rows("clients") if row["client_id"] == client)

    def test_1_from_the_paper_form_to_the_account(self):
        for number in "PA-01", "PA-03", "PA-05", "PA-07":
            with self.subTest(number):
                client = self.comes_in(number)
                self.assertNotEqual(self.status(client), "Open")
                self.opens(client)
                self.assertEqual(self.status(client), "Open")

    def test_2_more_evidence_is_asked_for(self):
        client = self.comes_in("PA-25")
        hand.decide(client=client, choice="ask", need=["Source of wealth evidence"])
        self.reaches(client, WAITING)
        self.assertEqual(hand.accounts(client=client), [])
        self.nobody_sees_why(client)

    def test_3_a_possible_sanctions_match(self):
        client = self.comes_in("PA-23")
        self.assertIn("You cannot approve yet", hand.decide(client=client, choice="approve"))
        hand.decide(client=client, choice="reject")
        time.sleep(8)  # some rounds of the program
        self.assertEqual((self.stage(client), hand.accounts(client=client)), (CHECKING, []))
        self.assertNotEqual(self.status(client), "Open")
        self.nobody_sees_why(client)

    def test_4_a_company_that_is_closed_on_the_register(self):
        client = self.comes_in("PA-24")
        self.assertIn("This company is closed on the register, so it can't become a client.", hand.decide(client=client, choice="approve"))
        time.sleep(8)
        self.assertEqual((self.stage(client), hand.accounts(client=client)), (CHECKING, []))

    def test_5_the_policy_admin_system_is_closed_in_between(self):
        hand.stop()
        client = crm.whole(self.browser, "PA-08")
        self.assertIsNotNone(client)
        time.sleep(10)
        self.assertNotEqual(self.stage(client), "Open")
        hand.start()
        self.reaches(client, CHECKING)
        self.assertTrue(crm.until(lambda: hand.has_case(client=client), 60))
        self.opens(client)

    def test_6_what_stays_where(self):
        self.assertEqual(hand.number_in_the_aml_part(), [])
        self.assertEqual(hand.hint_in_the_admin(), [])
        for table in "clients", "people", "papers", "contacts", "tasks":
            self.assertNotRegex(json.dumps([dict(row) for row in crm.parts.database.rows(table) if str(row["client_id"]).startswith("FW3")], default=str), WORDS_OF_THE_AML_TEAM, table)
        self.assertIs(crm.parts.section.ask("ready").get("practice"), False)

    def nobody_sees_why(self, client):
        for name in "newbusiness", "service", "teamleader", "payments", "clientcare":
            browser = crm.who(name)
            for path in f"/clients/{client}", f"/new-clients/client/{client}", "/new-clients", "/":
                answer = browser.get(path)
                if answer.status_code == 200:
                    self.assertNotRegex(re.sub(r"<(style|script).*?</\1>", "", answer.text, flags=re.DOTALL), WORDS_OF_THE_AML_TEAM, f"{name} {path}")


if __name__ == "__main__":
    given = argparse.ArgumentParser(description=__doc__)
    for name in "--crm", "--script", "--admin", "--aml":
        given.add_argument(name, required=True, type=Path)
    where, rest = given.parse_known_args()
    os.environ["NEW_CLIENTS_CORE_ADMIN"], os.environ["FERNHAVEN_CORE_ADMIN_KEY_ONBOARDING"] = "http://127.0.0.1:8005", secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        for name in FOLDERS:
            shutil.copytree((where.aml if name.startswith("Project 2") else where.crm) / name, Path(place) / name, ignore=LEFT_OUT)
        shutil.copytree(HERE.parent, Path(place) / HERE.parent.name, ignore=LEFT_OUT)
        waits = Path(place) / HERE.parent.name / "app" / "handover.py"
        code = waits.read_text(encoding="utf-8")
        assert "TRY_AGAIN, SAY_SO = 300," in code
        waits.write_text(code.replace("TRY_AGAIN, SAY_SO = 300,", "TRY_AGAIN, SAY_SO = 5,"), encoding="utf-8")  # it tries again after 5 seconds, not after 5 minutes
        hand = Hand(where.admin.resolve(), where.aml.resolve())
        try:
            sys.path.pop(0)  # this folder has a helpers.py too, and the CRM needs its own
            sys.path.insert(0, str(where.script.resolve()))
            from crm_joined import Joined
            crm = Joined(place)
            crm.start()
            try:
                done = unittest.main(argv=[sys.argv[0], *rest], exit=False, verbosity=2)
            finally:
                crm.stop()
        finally:
            hand.end()
    sys.exit(not done.result.wasSuccessful())
