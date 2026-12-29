"""The joined test of "New clients" with the real policy admin system, which starts the AML part itself.

    python code-tests/joined.py --admin "<a folder with Policy admin and what it needs beside it>"
        with a small stand-in for the AML part (stand_in_aml), so that each answer can be tried
    python code-tests/joined.py --admin "<the same>" --aml "<a folder with AML agent>"
        all three real programs. People of the AML team decide on the pages of the section "AML reviews"

The programs run in copies that are thrown away. Hidden files are left out of the copies. The AI model is a pretend one, and the client records are practice records.
"""
import argparse
import html
import http.cookiejar
import io
import itertools
import json
import os
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

import helpers
from pypdf import PdfReader
from test_opening import OPEN, MorePapers, WithTheAmlTeam
from test_papers import pdf

from app import adminlink, aml, asking, handover, opening, steps

HERE, ADMIN, AML = Path(__file__).resolve().parent, "Policy admin", "AML agent"
LEFT_OUT = shutil.ignore_patterns("app-data", ".venv", "__pycache__", "final", "final-*", "final questions*", "expected-answers*", ".git")
BESIDE = "Shared", "Shared/Clients/client-records.xlsx", "Shared/Clients", "Programs"
KEY = os.environ.get(adminlink.KEY) or secrets.token_urlsafe(32)  # joined_four.py gives it
ADDRESS = "http://127.0.0.1:8005"
# The policy admin system starts "python -m app.section". In the copy, that program gets the pretend model of the AML part's own tests
WITH_THE_PRETEND_MODEL = """if __name__ == "__main__":
    import functools
    sys.path[:0] = ["code-tests"]
    from right_details import stand_in
    create = functools.partial(create, ask=stand_in, is_running=lambda: True)
    serve()
"""


class Admin:
    """The policy admin system as a program, in a copy."""

    def __init__(self, source, place, aml=None):
        self.folder, self.aml = place / ADMIN, place / (AML if aml else "stand_in_aml")
        if aml:
            shutil.copytree(aml / AML, self.aml, ignore=LEFT_OUT)
            program = self.aml / "app" / "section.py"
            before, start, _ = program.read_text(encoding="utf-8").partition('if __name__ == "__main__":')
            assert start
            program.write_text(before + WITH_THE_PRETEND_MODEL, encoding="utf-8")
        shutil.copytree(source / ADMIN, self.folder, ignore=LEFT_OUT)
        for name in BESIDE:
            if (source / name).is_dir():
                shutil.copytree(source / name, place / name, ignore=LEFT_OUT)
            elif (source / name).exists() and not (place / name).exists():
                (place / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / name, place / name)
        if not aml:
            shutil.copytree(HERE / "stand_in_aml", self.aml, ignore=LEFT_OUT)
        settings = self.folder / "settings.json"
        settings.write_text(json.dumps(json.loads(settings.read_text(encoding="utf-8")) | {"aml_reviews": "on", "new_clients": "on", "aml_folder": f"../{self.aml.name}", "aml_python": ""}), encoding="utf-8")
        self.output, self.running = place / "window.txt", None

    def start(self):
        with self.output.open("a", encoding="utf-8") as window:
            self.running = subprocess.Popen([sys.executable, "-m", "app.main"], cwd=self.folder, env=os.environ | {adminlink.KEY: KEY}, stdin=subprocess.DEVNULL, stdout=window, stderr=window)
        for _ in range(300):
            if self.asks("/link/new-clients/cases/FW9999/answer") == 404:
                return
            if self.running.poll() is not None:
                break
            time.sleep(0.1)
        raise AssertionError("The policy admin system or the stand-in did not start: " + self.output.read_text(encoding="utf-8")[-2000:])

    def stop(self):
        self.running.send_signal(signal.SIGINT)  # like Ctrl+C in its window. After terminate() its AML part would go on running
        self.running.wait(20)

    @staticmethod
    def asks(path, key=KEY):
        try:
            asking.Door(ADDRESS, key).ask(path)
            return 200
        except asking.Silent as silent:
            return silent.number

    def decide(self, client_id, answer, pass_number=1, **more):
        """What a person in the AML team decides."""
        file = self.aml / "decided.json"
        now = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        file.write_text(json.dumps(now | ({client_id: {"answer": answer, "pass_number": pass_number} | more} if client_id else more)), encoding="utf-8")

    def seen(self):
        return json.loads((self.aml / "seen.json").read_text(encoding="utf-8"))

    def accounts(self, client_id):
        with sqlite3.connect(next((self.folder / "app-data").glob("*admin*.sqlite"), self.folder / "app-data" / "core-admin.sqlite")) as db:
            return db.execute("SELECT number, status FROM accounts WHERE client_id = ? ORDER BY number", [client_id]).fetchall()


class Team:
    """People at their browsers: the pages of the policy admin system, with its section "AML reviews"."""

    def __init__(self):
        self.browsers = {}
        page = self._open(self._browser(), "/set-up", {})
        self.passwords = dict(re.findall(r"<td>(\w+)</td>.*?<code>([^<]+)</code>", page, re.DOTALL))  # only in memory

    @staticmethod
    def _browser():
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    @staticmethod
    def _open(browser, path, form=None):
        with browser.open(ADDRESS + path, None if form is None else urllib.parse.urlencode(form).encode(), timeout=60) as answer:
            return answer.read().decode("utf-8")

    def ask(self, name, path, form=None):
        if name not in self.browsers:
            self.browsers[name] = self._browser()
            self._open(self.browsers[name], "/sign-in", {"name": name, "password": self.passwords[name]})
        return self._open(self.browsers[name], path, form)

    def reviewed(self, client_id, name="mlro"):
        """The page of the client, when the review that started by itself has finished."""
        for _ in range(300):
            page = self.ask(name, f"/aml/client/{client_id}")
            if 'name="review"' in page:
                return page
            time.sleep(0.1)
        raise AssertionError("No review: " + words(page)[-1500:])

    @staticmethod
    def _hidden(page, path):
        form = re.search(rf'<form method="post" action="/aml/client/FW\d+/{path}">.*?</form>', page, re.DOTALL)
        return dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form[0])) if form else None

    def judge(self, client_id):
        """The Senior AML Analyst judges where the money comes from, when the review waits for that."""
        if 'id="judge"' in (page := self.reviewed(client_id, "senioraml")):
            self.ask("senioraml", f"/aml/client/{client_id}/change", self._hidden(page[page.index('id="judge"'):], "change") | {"to": "Clear", "reason": "The words fit the job and the papers."})

    def mark_as_false(self, client_id):
        """The MLRO says that a match is another person with the same name."""
        while form := re.search(r'<form method="post" action="/aml/client/FW\d+/change">(?:(?!</form>).)*name="what" value="match:\d+"(?:(?!</form>).)*?value="false match".*?</form>', self.reviewed(client_id), re.DOTALL):
            hidden = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', form[0]))
            self.ask("mlro", f"/aml/client/{client_id}/change", hidden | {"to": "false match", "reason": "Another person: the date of birth is a different one."})

    def decide(self, client_id, choice, need=()):
        """The MLRO decides."""
        self.judge(client_id)
        page = self.reviewed(client_id)
        boxes = {label: name for name, label in re.findall(r'name="(need\d+)"[^>]*> ([^<]+)</label>', page)}
        notes = {name: "Settled with the papers of the case." for name in re.findall(r'name="(note\d+)"', page)}
        after = self.ask("mlro", f"/aml/client/{client_id}/decide", self._hidden(page, "decide") | notes | {boxes[one]: "yes" for one in need} | {"choice": choice, "reason": "Decided in the joined test."})
        return words(after)


def words(page):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<(style|script)>.*?</\1>|<[^>]+>", " ", page, flags=re.DOTALL)))


A_NUMBER = r"\b[A-CEGHJ-PQR-TW-Z]{2} ?\d\d ?\d\d ?\d\d ?[A-D]\b"  # a National Insurance number, also a made-up one with QQ
A_HINT = r"More papers needed|Phone the AML team|Being checked|approval_number|pass_number|files_wanted|AML-\d|S-002|P-002"  # what only the AML part and New clients know


def text_of(file):
    data = file.read_bytes()
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages) if data[:5] == b"%PDF-" else data.decode("latin-1")


class Door(asking.Door):
    """Each test starts with an empty "New clients", and its first application is AP-0001 again. The policy admin system goes on, so there each test gets numbers of its own."""
    tests = itertools.count(1)

    def __init__(self):
        super().__init__(ADDRESS, KEY)
        self.test = next(self.tests)

    def ask(self, path, given=None, *more):
        if given and path in (adminlink.CASES, adminlink.ACCOUNTS, adminlink.ACCOUNTS + "/take-back"):
            given = re.sub(rb'"AP-0(\d{3})"', rf'"AP-{self.test}\1"'.encode(), given)
        return super().ask(path, given, *more)


admin = team = None


class Joined(WithTheAmlTeam):
    """Each test has clients of its own, because the policy admin system goes on for the whole run."""

    def start(self):
        super().start()
        door = Door()
        self.parts.aml, self.parts.policy = adminlink.Cases(door), adminlink.Accounts(door)

    def line(self, client_id):
        """What the policy admin system gets when an account has to be made."""
        return opening.line_for_the_account(self.parts, self.application("AP-0002"), 1)

    def take_case(self, number):
        with mock.patch.object(self.parts.aml, "prepare", lambda *_: None, create=True):
            self.case(number)
        self.rounds()

    def rounds(self, number=3):
        for _ in range(number):
            self.parts.aml_away = None  # a minute later
            steps.run_once(self.parts)


class WithTheStandIn(Joined):
    """One at a time, in this order."""

    def test_1_a_plain_client_opens_only_after_the_approval(self):
        self.take_case(1)
        self.assertEqual((self.stage(), admin.accounts("FW3001")), ("Being checked", []))
        seen = admin.seen()
        self.assertEqual(({kind for _, kind in seen["papers"]["FW3001"].values()}, set(seen["papers"]["FW3001"])), ({"%PDF-"}, {"FW3001-P02", "FW3001-P03"}))
        admin.decide("FW3001", "Approved", approval_number="A-1")
        self.rounds()
        self.assertEqual((self.account(), admin.accounts("FW3001")), (OPEN, [("AC3001-1", "Waiting for the first money")]))
        self.rounds()
        self.assertEqual(len(admin.accounts("FW3001")), 1)

    def test_2_joint_clients_a_company_and_a_trust(self):
        opened = 0
        for number in range(3, 13):
            with self.subTest(number):
                self.setUp()
                client_id = f"FW30{number:02d}"
                self.take_case(number)
                if self.stage() != "Being checked":
                    continue
                admin.decide(client_id, "Approved", approval_number="A-2")
                self.rounds()
                self.assertEqual((self.account(), [status for _, status in admin.accounts(client_id)]), (OPEN, ["Waiting for the first money"]))
                opened += 1
        print(f"Opened together: {opened} other applications")
        self.assertGreaterEqual(opened, 4)

    def test_3_more_papers_a_call_and_on_hold(self):
        self.take_case(25)
        admin.decide("FW3025", "Phone the AML team")
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3025")), ("Being checked", []))
        admin.decide("FW3025", "More papers needed", papers=["Source of wealth evidence"])
        self.rounds()
        self.assertEqual(self.stage(), "Waiting for the client")

    def test_4_a_stop_or_an_old_approval_makes_no_account(self):
        self.take_case(23)
        admin.decide("FW3023", "Approved", approval_number="A-4")
        admin.decide(None, None, stopped=["FW3023"])
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3023")), ("Ready to open", []))
        self.assertEqual(self.sent("AP-0002")[-1][0], "M1")
        handover.pass_on(self.parts, self.application("AP-0002"))
        admin.decide(None, None, stopped=[])
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3023")), ("Being checked", []))
        admin.decide("FW3023", "Approved", 2, approval_number="A-5")
        self.rounds()
        self.assertEqual((self.account(), len(admin.accounts("FW3023"))), (OPEN, 1))

    def test_5_taken_back_and_a_late_line(self):
        self.take_case(2)
        client_id = self.application("AP-0002")["client_id"]
        self.assertEqual(self.stage(), "Being checked")
        admin.decide(client_id, "Approved", approval_number="A-6")
        self.assertTrue(self.parts.policy.take_back("AP-0002", 1))  # its answer got lost
        self.rounds(1)
        self.assertEqual(admin.accounts(client_id), [])
        self.rounds(2)
        self.assertEqual((self.account(), [status for _, status in admin.accounts(client_id)]), (OPEN, ["Waiting for the first money"]))
        self.assertTrue(self.parts.policy.take_back("AP-0002", 2))
        self.assertEqual([status for _, status in admin.accounts(client_id)], ["Closed, never opened"])

    def test_6_the_policy_admin_system_is_closed_in_between(self):
        self.take_case(24)
        client_id = self.application("AP-0002")["client_id"]
        admin.stop()
        self.rounds()
        self.assertEqual(self.stage(), "Being checked")
        admin.start()  # the stand-in is new too, and lost the case
        self.rounds()
        self.assertIn(client_id, admin.seen()["cases"])

    def test_7_nothing_of_a_case_stays_in_the_policy_admin_system(self):
        for key in "", "wrong", KEY[:-1]:
            self.assertEqual(admin.asks("/link/new-clients/cases/FW3001/answer", key), 401)
        hint = re.compile(rb"More papers needed|Phone the AML team|Being checked|approval_number|pass_number|files_wanted|A-[1-6]\b|" + KEY.encode())
        for file in [*(admin.folder / "app-data").rglob("*"), admin.output]:
            if file.is_file():
                self.assertIsNone(hint.search(file.read_bytes()), file.name)
        self.assertNotRegex(admin.output.read_text(encoding="utf-8"), r"FW30\d\d")


class WithAllThree(Joined):
    """New clients, the policy admin system and the AML part, all real."""

    def opens(self, number):
        self.setUp()
        client_id = f"FW30{number:02d}"
        self.take_case(number)
        self.assertEqual((self.stage(), admin.accounts(client_id)), ("Being checked", []))
        after = team.decide(client_id, "approve")
        self.rounds()
        self.assertEqual((self.account(), [status for _, status in admin.accounts(client_id)]), (OPEN, ["Waiting for the first money"]), after[-1500:])

    def test_1_every_type_of_client_opens_after_a_person_approved_it(self):
        for number, what in (1, "one person"), (4, "joint clients"), (5, "company"), (7, "regulated firm"), (8, "trust"):
            with self.subTest(what, number=number):
                self.opens(number)

    def test_2_no_account_while_nobody_decided_and_only_one_afterwards(self):
        self.take_case(2)
        self.assertEqual(self.stage(), "Being checked")
        team.judge("FW3002")
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3002")), ("Being checked", []))
        team.decide("FW3002", "approve")
        self.rounds(6)
        self.assertEqual((self.account(), len(admin.accounts("FW3002"))), (OPEN, 1))

    def test_3_more_papers_a_second_pass_and_then_open(self):
        self.take_case(25)
        self.assertIn("P-002", team.reviewed("FW3025"))  # a name like one on the list of politicians
        team.decide("FW3025", "ask", ["Source of wealth evidence"])
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3025")), ("Waiting for the client", []))
        self.on(5)
        self.assertEqual(self.sent("AP-0002")[1:], [("M2", "2027-01-05")])
        self.assertIn("Source of wealth evidence of Rosalind Achterberg", self.words("AP-0002"))
        self.assertNotRegex(self.words("AP-0002"), "P-002|politic|match|rating|Decided in")
        MorePapers.evidence(self, issue_date="2027-01-04")
        paper = self.parts.crm.client("FW3025")["papers"][-1]
        (self.parts.crm.folder / "FW3025" / paper["file"]).write_bytes(pdf("Payslip", "Name Rosalind Achterberg", "Date 30 December 2026", "Pay for the month 6,000 pounds", "Made-up paper"))
        self.on(4)  # the other two programs stay on 4 January, and an account cannot open on a later day than theirs
        self.rounds()
        self.assertEqual(self.stage(), "Being checked")
        team.mark_as_false("FW3025")
        after = team.decide("FW3025", "approve")
        self.rounds()
        self.assertEqual((self.account(), len(admin.accounts("FW3025"))), (OPEN, 1), after[-1500:])

    def test_4_a_possible_sanctions_match_opens_nothing_and_shows_nothing(self):
        self.take_case(23)
        self.assertIn("You cannot approve yet", team.decide("FW3023", "approve"))
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3023")), ("Being checked", []))
        before = self.page("service")
        team.decide("FW3023", "reject")
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3023")), ("Being checked", []))
        self.assertEqual(self.page("service"), before)
        self.assertFalse(self.parts.policy.make(self.line("FW3023")))  # also when somebody asks for the account directly

    def test_5_an_old_approval_does_not_open_a_changed_case(self):
        self.take_case(6)
        team.decide("FW3006", "approve")
        handover.pass_on(self.parts, self.application("AP-0002"))
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3006")), ("Being checked", []))
        self.assertFalse(self.parts.policy.make(self.line("FW3006")))
        team.decide("FW3006", "approve")
        self.rounds()
        self.assertEqual((self.account(), len(admin.accounts("FW3006"))), (OPEN, 1))

    def test_5b_a_company_that_is_closed_cannot_be_approved_and_gets_no_account(self):
        self.take_case(24)
        self.assertIn("This company is closed on the register, so it can't become a client.", team.decide("FW3024", "approve"))
        self.rounds()
        self.assertEqual((self.stage(), admin.accounts("FW3024")), ("Being checked", []))

    def test_6_a_file_that_is_refused_for_good(self):
        case = json.loads((HERE / "example-case.json").read_text(encoding="utf-8").replace("FW3001", "FW3901"))
        self.parts.aml.take(case)
        paper = case["papers"][0]["paper_id"]
        good = pdf("Passport", "Full name Tamsin Orchardleigh")
        for data, number in (pdf("Number AB 12 34 56 C"), 422), (b"hello", 415), (b"%PDF-" + b"x" * 20 * 1024 * 1024, 413):
            with self.assertRaises(aml.FileRefused) as why:
                self.parts.aml.send_file("FW3901", paper, "a.pdf", data)
            self.assertEqual(why.exception.number, number)
        self.parts.aml.send_file("FW3901", paper, "a.pdf", good)
        with self.assertRaises(aml.FileRefused) as why:
            self.parts.aml.send_file("FW3901", paper, "a.pdf", good + b" ")
        self.assertEqual(why.exception.number, 409)

    def test_7_everything_is_closed_in_between(self):
        self.take_case(3)
        self.assertEqual(self.stage(), "Being checked")
        admin.stop()
        self.rounds()
        self.assertEqual(self.stage(), "Being checked")
        admin.start()
        team.browsers.clear()
        team.decide("FW3003", "approve")
        self.rounds()
        self.assertEqual((self.account(), len(admin.accounts("FW3003"))), (OPEN, 1))

    def test_8_what_stays_where(self):
        """No National Insurance number in the AML part, and nothing about the checks in the policy admin system."""
        kept = [file for file in (admin.aml / "app-data").rglob("*") if file.is_file()]
        self.assertGreater(len(kept), 10)
        for file in kept:
            self.assertIsNone(re.search(A_NUMBER, text_of(file)), file.name)
        for file in [*(admin.folder / "app-data").rglob("*"), admin.output]:
            if file.is_file():
                data = file.read_bytes().decode("latin-1")
                self.assertIsNone(re.search(A_HINT, data), file.name)
                self.assertNotIn(KEY, data, file.name)


if __name__ == "__main__":
    given = argparse.ArgumentParser(description=__doc__)
    given.add_argument("--admin", required=True, type=Path)
    given.add_argument("--aml", type=Path)
    arguments, rest = given.parse_known_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        admin = Admin(arguments.admin.resolve(), Path(folder), arguments.aml and arguments.aml.resolve())
        try:
            admin.start()
            team = Team() if arguments.aml else None
            unittest.main(argv=[sys.argv[0], *(rest or ["WithAllThree" if arguments.aml else "WithTheStandIn"])], exit=False, verbosity=2)
        finally:
            admin.stop()
