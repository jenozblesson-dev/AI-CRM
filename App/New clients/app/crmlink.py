"""The client records in the CRM itself, over its link (part 10 of the plan of the section). It has the same questions as the stand-in in crm.py.

Nothing of a record is kept here. A paper is needed as a file while the program looks at it, so it lies in a folder of this run that is deleted at the end.
Every answer that is not one of the four agreed ones means "not reached": nothing is sent or opened, and the next round tries again.
"""
import atexit
import base64
import json
import tempfile
from pathlib import Path
from urllib.parse import quote

from app import asking, crm, files

ADDRESS, KEY = "NEW_CLIENTS_CRM", "FERNHAVEN_CRM_KEY_ONBOARDING"
AT = "/link/new-clients"
FOLDER = "fernhaven-new-clients-"
MEANS = {404: crm.UnknownClient, 409: crm.Refused}


class Crm:
    def __init__(self, door):
        self.door = door
        self._papers = Path(tempfile.mkdtemp(prefix=FOLDER))
        atexit.register(self.close)

    def close(self):
        files.clean_up(self._papers)
        atexit.unregister(self.close)

    # Asking

    def new_clients(self):
        return self._not_open(confirmed=True)

    def not_confirmed(self):
        return self._not_open(confirmed=False)

    def _not_open(self, confirmed):
        return [one["client_id"] for one in self._json("", "clients") if one["confirmed"] == confirmed and one["status"] == "Not open yet"]

    def waiting_forms(self):
        """The scanned forms that a person has not confirmed yet, with the number of the file and what the CRM read so far."""
        return [one | {"form_id": str(one["form_id"])} for one in self._json("-forms", "forms")]

    def waiting_form(self, form_id):
        place = self._papers / "waiting"
        file = place / f"{Path(form_id).name}.pdf"
        files.make_folder(place, files.PAPER)
        files.save(file, self._ask(f"-forms/{quote(form_id)}"), files.PAPER)
        return file

    def client(self, client_id):
        return self._json(f"/{quote(client_id)}")

    def file_of(self, client_id, paper_id):
        """A paper never changes under its number, so it is fetched once."""
        paper = next(one for one in self.client(client_id)["papers"] if one["paper_id"] == paper_id)
        place = self._papers / Path(client_id).name / Path(paper_id).name
        file = place / Path(paper["file"]).name
        if not file.exists():
            files.make_folder(place, files.PAPER)
            files.save(file, self._ask(f"/{quote(client_id)}/papers/{quote(paper_id)}"), files.PAPER)
        return file

    # Telling

    def file_paper(self, client_id, kind, issued, data, read):
        self._tell(client_id, "papers", type=kind, issue_date=issued, read=read | {"issue_date": issued}, file=base64.b64encode(data).decode())

    def add_contact(self, client_id, entry):
        self._tell(client_id, "contacts", **{key: value for key, value in entry.items() if key != "client_id"})

    def set_status(self, client_id, status, application_id=None, opening=None):
        self._tell(client_id, "status", status=status, application_id=application_id, opening=opening)

    def prepare_change(self, *, client_id, **change):
        self._tell(client_id, "prepared-changes", **change)

    def take_change(self, *, client_id, **change):
        self._tell(client_id, "changes", **change)

    def decided_change(self, client_id, contact_id, person_id, detail):
        return crm.decided(self.client(client_id), contact_id, person_id, detail)

    # The link

    def _tell(self, client_id, what, **given):
        self._ask(f"/{quote(client_id)}/{what}", json.dumps(given).encode())

    def _json(self, path, name=None):
        try:
            found = json.loads(self._ask(path))
            return found[name] if name else found | {}
        except (ValueError, KeyError, TypeError):
            raise crm.NotReached("no record") from None

    def _ask(self, path, body=None):
        try:
            return self.door.ask(AT + path, body)
        except asking.Silent as silent:
            raise MEANS.get(silent.number, crm.NotReached)(silent.number or "no answer") from None


def forget_old_papers():
    """What a run left behind that was cut off."""
    for folder in Path(tempfile.gettempdir()).glob(f"{FOLDER}*"):
        files.clean_up(folder)


def from_the_environment():
    """The records of the CRM, or None for the practice records."""
    door = asking.from_the_environment(ADDRESS, KEY, "New clients")
    if not door:
        return None
    forget_old_papers()
    return Crm(door)
