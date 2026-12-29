"""The account in the policy admin system (tool 6). It is made first, and only then the client is "Open" in the CRM.

The policy admin system asks the AML part itself if this application is approved, and makes no account without a clear yes. Until the two are joined,
this stand-in gives prepared practice answers. The number of the opening is 1 the first time, and 2 after the account was taken back. The same line again makes nothing twice.
"""
import json
from pathlib import Path

from app import files

MADE, REFUSED = "Made", "Refused"


class NotReached(Exception):
    """The policy admin system does not answer. Nothing opens and nothing is set back until it does."""


class Over(Exception):
    """This opening was taken back, and the answer to that got lost. The next one needs the next number."""


class StandIn:
    """accounts: {"AP-0001/1": the line}. refuses: the clients whose account cannot be made. has_money: the clients whose account cannot be taken back."""

    def __init__(self, file=None):
        self.file, self.accounts, self.closed = Path(file) if file else None, {}, []
        self.refuses, self.has_money = set(), set()
        if self.file and self.file.exists():
            kept = json.loads(files.read_text(self.file, files.OF_THE_POLICY_ADMIN))
            self.accounts, self.closed = kept["accounts"], kept["closed"]

    def make(self, line):
        """True when the account exists now, "Waiting for the first money"."""
        if _key(line["application_id"], line["opening"]) in self.closed:
            raise Over
        if line["client_id"] in self.refuses:
            return False
        self.accounts.setdefault(_key(line["application_id"], line["opening"]), line)
        self._save()
        return True

    def take_back(self, application_id, opening):
        """True when no account of this opening is left. It gets the status "Closed, never opened", because no account is ever deleted there. False when money has arrived."""
        key = _key(application_id, opening)
        line = self.accounts.get(key)
        if line and line["client_id"] in self.has_money:
            return False
        if key not in self.closed:  # also when there was no account, so that a line that arrives late makes nothing
            self.closed.append(key)
            self._save()
        return True

    def _save(self):
        if self.file:
            files.make_folder(self.file.parent, files.OF_THE_POLICY_ADMIN)
            files.save(self.file, json.dumps({"accounts": self.accounts, "closed": self.closed}), files.OF_THE_POLICY_ADMIN)


def _key(application_id, opening):
    return f"{application_id}/{opening}"
