"""The AML part and the policy admin system themselves, over the link of the policy admin system. They have the same questions as the stand-ins in aml.py and policy.py.

The policy admin system passes a case on to the AML part and keeps nothing of it. Everything but a clear answer means "not reached": nothing opens, and the next round tries again.
"""
import json
import mimetypes
from urllib.parse import quote

from app import aml, asking, policy
from app.asking import Door

ADDRESS, KEY = "NEW_CLIENTS_CORE_ADMIN", "FERNHAVEN_CORE_ADMIN_KEY_ONBOARDING"
REFUSED = 409, 413, 415, 422  # the same number belongs to another file, too large, another kind of file, a National Insurance number
CASES, ACCOUNTS = "/link/new-clients/cases", "/link/new-accounts"


def _json(door, path, given=None):
    try:
        found = json.loads(door.ask(path, None if given is None else json.dumps(given).encode()))
    except ValueError:
        raise asking.Silent from None
    if not isinstance(found, dict):
        raise asking.Silent
    return found


class Cases:
    """The AML part, in the place of aml.StandIn."""

    def __init__(self, door):
        self.door = door

    def take(self, case):
        """Only the case, and not its files. This is called while the database waits, and the files can take longer."""
        self._ask("", case)

    def answer(self, client_id):
        given = self._ask(f"/{quote(client_id)}/answer")
        if set(given) == {"files_wanted"} and isinstance(given["files_wanted"], list) and given["files_wanted"]:
            raise aml.FilesWanted(given["files_wanted"])
        if "answer" not in given:
            raise aml.NotReached
        return aml.read_answer(given)

    def send_file(self, client_id, paper_id, name, data):
        try:
            self.door.ask(f"{CASES}/{quote(client_id)}/papers/{quote(paper_id)}", data, mimetypes.guess_type(name)[0] or "application/octet-stream")
        except asking.Silent as silent:
            raise (aml.FileRefused(silent.number) if silent.number in REFUSED else aml.NotReached) from None

    def _ask(self, path, given=None):
        try:
            return _json(self.door, CASES + path, given)
        except asking.Silent as silent:
            raise (aml.NoCase if silent.number == 404 and given is None else aml.NotReached) from None


class Accounts:
    """The policy admin system, in the place of policy.StandIn."""

    def __init__(self, door):
        self.door = door

    def make(self, line):
        given = self._ask("", line)
        match given.get("made"), given.get("taken_back", False):
            case True, False:
                return True
            case False, False:
                return False
            case False, True:
                raise policy.Over
        raise policy.NotReached

    def take_back(self, application_id, opening):
        taken = self._ask("/take-back", {"application_id": application_id, "opening": opening}).get("taken_back")
        if taken is not True and taken is not False:
            raise policy.NotReached
        return taken

    def _ask(self, path, given):
        try:
            return _json(self.door, ACCOUNTS + path, given)
        except asking.Silent:
            raise policy.NotReached from None


def from_the_environment():
    """(the AML part, the accounts), or None for the practice answers."""
    door = asking.from_the_environment(ADDRESS, KEY, "New clients")
    return (Cases(door), Accounts(door)) if door else None
