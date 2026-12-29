"""Shared by the tests: the whole app in a folder that is thrown away afterwards."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

import run_on_copy
from fastapi.testclient import TestClient

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from app import crm, main, model  # noqa: E402

PRACTICE = PROJECT / "tests" / "practice-crm.json"


def fingerprints(place):
    """{file: its content as a short code}, to see that a test changed nothing. Closed files, and what a program makes for itself, are never opened (run_on_copy.NEVER_COPIED)."""
    found = {}
    for one in place.iterdir():
        if one.name != ".git" and not any(one.match(name) for name in run_on_copy.NEVER_COPIED):
            found |= fingerprints(one) if one.is_dir() else {str(one): hashlib.sha256(one.read_bytes()).hexdigest()}
    return found


def no_model(messages, schema):
    raise model.ModelStopped("The code tests never ask the real model.")


class AppTest(unittest.TestCase):
    """The app as it is on 4 January 2027, with Rowan Ackerley (FW1016) as the only new client."""

    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.folder, self.now = Path(place.name) / "app-data", 1_000_000.0
        self.model = no_model
        self.start()

    def start(self):
        """Starts the app. Called again, it is the same app after it was closed."""
        self.parts = main.everything(self.folder)
        self.parts.clock = lambda: self.now
        self.parts.ask = self.parts.runs.ask = self.model
        self.parts.runs.run_checks = None  # it would start all these tests again
        self.parts.runs.in_background = self.parts.copy.in_background = False
        self.app = main.create_app(self.parts)

    def add_practice_client(self, number, **changes):
        """Puts one of the 26 practice applications into the stand-in for the CRM, as the CRM would after reading the form."""
        client_id = crm.practice_client(self.parts.crm, PRACTICE, f"PA-{number:02d}")
        for key, value in changes.items():
            self.parts.crm.change(client_id, **{key: value})
        return client_id

    def browser(self, name=None):
        """A browser behind the CRM. Without a name, the CRM named nobody."""
        return TestClient(self.app, headers={"X-Person": name} if name else {})

    def tasks(self, name):
        """The words of the tasks that this person has in the CRM, with the names of the clients and the addresses."""
        return "\n".join(f'{one["client_name"]} {one["application_id"]} {one["words"]} and {one["more"]} more {one["address"]}' for one in self.sign_in(name).get("/link/tasks").json()["tasks"])

    def sign_in(self, name):
        """The CRM signs people in. Here the tests go straight to the pages, without the key and the /new-clients of section.py (test_section.py)."""
        return self.browser(name)
