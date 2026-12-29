"""What this tool gets from the CRM, and what it gives back.

In the section "New clients" the records come over the link of the CRM (crmlink.py). In the test copy, in the code tests and without a CRM
this stand-in takes its place. It keeps the same fields as the CRM, in a folder of its own, and changes nothing in the CRM.
"""
import json
from datetime import datetime
from pathlib import Path

import openpyxl

from app import files

PROJECTS = Path(__file__).resolve().parent.parent.parent
CLIENT_RECORDS = PROJECTS / "Shared" / "Clients" / "client-records.xlsx"
CONTACT_DETAILS = PROJECTS / "Shared" / "Clients" / "client-contacts.xlsx"
NOT_OPEN = "FW1016"  # the only client whose account is not open yet. The CRM knows it in the same way
PLEASE_CHECK = "crm:/check"  # the page of the CRM where a prepared change waits. crm: is taken away in section.py
OF_ANOTHER_CLIENT = "belongs to another client"  # all that the CRM says about such a file
NOTHING_GIVEN = {"", "Not given yet."}

CLIENT = {"Client ID": "client_id", "Client name": "client_name", "Client type": "client_type", "Product": "product", "Amount (pounds)": "amount", "Country": "country",
          "Client since": "client_since", "How we met": "how_met", "Regulated firm?": "regulated", "Source of wealth (as told by the client)": "source_of_wealth"}
CONTACT = {"Main contact": "main_contact", "Email address": "email", "Phone number": "phone", "Prefers": "prefers"}
PERSON = {"Person ID": "person_id", "Client ID": "client_id", "Role": "role", "Full name": "full_name", "Date of birth": "date_of_birth", "Nationality": "nationality",
          "Country": "country", "Address": "address", "Share owned (%)": "share_owned", "Job": "job"}


class UnknownClient(Exception):
    pass


class Refused(Exception):
    """The client is not "Not open yet" any more, or the old value is not the one that the CRM holds."""


class NotReached(Exception):
    """The CRM does not answer. Nothing is sent or opened until it is back."""


class StandIn:
    """One folder for each client: record.json and the client's papers."""

    def __init__(self, folder):
        self.folder = Path(folder)
        if not self.folder.exists():
            self.add(_rowan_ackerley())

    def add(self, record, source=None):
        client_id = record["client"]["client_id"]
        place = self.folder / client_id
        files.make_folder(place, files.RECORD)
        for paper in record["papers"]:
            files.copy(Path(source) / paper["file"], place / paper["file"])
        self._save(client_id, record)
        return client_id

    def new_clients(self):
        """The clients whose account is not open yet. A scan that nobody confirmed is left out, as in the CRM's own link."""
        return self._not_open(confirmed=True)

    def not_confirmed(self):
        return self._not_open(confirmed=False)

    def waiting_forms(self):
        """The scanned forms that a person has not confirmed yet. Here the number of a form is the number of its client. In the CRM there is no client at that time."""
        waiting = [self.client(client_id) for client_id in self.not_confirmed()]
        return [dict(form_id=record["client"]["client_id"], client_type=record["client"]["client_type"], product=record["client"]["product"]) for record in waiting if _form_of(record)]

    def waiting_form(self, form_id):
        return self.file_of(form_id, _form_of(self.client(form_id))["paper_id"])

    def _not_open(self, confirmed):
        everyone = [self.client(place.name) for place in sorted(self.folder.iterdir()) if (place / "record.json").exists()]
        return [record["client"]["client_id"] for record in everyone if record["client"]["status"] == "Not open yet" and record["confirmed"] == confirmed]

    def client(self, client_id):
        try:
            return json.loads(files.read_text(self.folder / client_id / "record.json", files.RECORD))
        except FileNotFoundError:
            raise UnknownClient(client_id) from None

    def file_of(self, client_id, paper_id):
        paper = next(p for p in self.client(client_id)["papers"] if p["paper_id"] == paper_id)
        return self.folder / client_id / paper["file"]

    def file_paper(self, client_id, kind, issued, data, read):
        """Puts a paper that this tool made into the CRM. The real CRM takes it from its folder "incoming"."""
        record = self.client(client_id)
        paper_id = f"{client_id}-P{max((int(one['paper_id'].rpartition('P')[2]) for one in record['papers']), default=0) + 1:02d}"
        name = f"{paper_id} {kind}.pdf"
        files.save(self.folder / client_id / name, data, files.PAPER)
        record["papers"].append(dict(paper_id=paper_id, client_id=client_id, person_id=None, type=kind, issue_date=issued, expiry_date=None, added_on=issued, file=name, read=read | {"issue_date": issued}, original_by_post="No"))
        self._save(client_id, record)

    def add_contact(self, client_id, entry):
        """A message is also a contact entry of the client. An entry with the same number takes the place of the first one."""
        record = self.client(client_id)
        others = [one for one in record.get("contacts", ()) if one["contact_id"] != entry["contact_id"]]
        self._save(client_id, record | {"contacts": [*others, entry]})

    def set_status(self, client_id, status, application_id=None, opening=None):
        """Not open yet, Open or Application closed. Only this tool may change it. An open client keeps the number of its application, so that a second try after a stop is known.
        opening: 1 the first time, and 2 after the account was set back. The same line again changes nothing."""
        opened_by = application_id if status == "Open" else None
        record = self.client(client_id)
        if status == record["client"]["status"] == "Open" and opened_by == record.get("opened_by"):
            return
        self._save(client_id, record | {"client": record["client"] | {"status": status}, "opened_by": opened_by})

    # A new detail that a client gave in an email

    def prepare_change(self, *, application_id, contact_id, client_id, person_id, detail, old, new):
        """A contact detail. Only a person in the CRM confirms it, by the CRM's own rules. The same change again stays the same one."""
        record = self.client(client_id)
        change_id = _change_id(client_id, contact_id, person_id, detail)
        known = next((one for one in record.get("prepared_changes", ()) if one["change_id"] == change_id), None)
        if known and (known["decision"] or known["old"] == old == _held(record, person_id)[detail]):
            return
        _only_if_it_fits(record, person_id, detail, old)
        change = dict(change_id=change_id, application_id=application_id, contact_id=contact_id, person_id=person_id, detail=detail, old=old, new=new, decision=None)
        self._save(client_id, record | {"prepared_changes": [*(one for one in record.get("prepared_changes", ()) if one["change_id"] != change_id), change]})

    def decided_change(self, client_id, contact_id, person_id, detail):
        """The change with the decision of the CRM, or None."""
        return decided(self.client(client_id), contact_id, person_id, detail)

    def take_change(self, *, application_id, contact_id, client_id, person_id, detail, old, new, who, when):
        """Any other detail, which New Business has confirmed here. The same change again changes nothing."""
        record = self.client(client_id)
        change = dict(application_id=application_id, contact_id=contact_id, person_id=person_id, detail=detail, old=old, new=new)
        if any(change.items() <= one.items() for one in record.get("changes", ())) and _held(record, person_id)[detail] == new:
            return
        _only_if_it_fits(record, person_id, detail, old)
        self._change(client_id, record, change, who, when)

    def prepared_changes(self, client_id):
        """What waits on the CRM's page "Please check". This tool itself calls it only in tests."""
        return [one for one in self.client(client_id).get("prepared_changes", ()) if not one["decision"]]

    def decide_change(self, client_id, change_id, decision, who, opened_at, decided_at, value=None):
        """What a person does in the CRM. This tool itself calls it only in tests."""
        record = self.client(client_id)
        change = next(one for one in record["prepared_changes"] if one["change_id"] == change_id)
        change |= dict(decision=decision, used=None if decision == "Not used" else value or change["new"], who=who, opened_at=opened_at, decided_at=decided_at)
        if change["used"] is None:
            self._save(client_id, record)
        else:
            self._change(client_id, record, {key: change[key] for key in ("application_id", "contact_id", "person_id", "detail", "old")} | {"new": change["used"]}, who, decided_at)

    def _change(self, client_id, record, change, who, when):
        """The new value counts, and the old one stays in the record."""
        _held(record, change["person_id"])[change["detail"]] = change["new"]
        self._save(client_id, record | {"changes": [*record.get("changes", ()), change | {"who": who, "when": when}]})

    def change(self, client_id, **parts):
        """A change made in the CRM, such as a person who confirms a scan. This tool itself calls it only in tests."""
        self._save(client_id, self.client(client_id) | parts)

    def _save(self, client_id, record):
        files.save(self.folder / client_id / "record.json", json.dumps(record, indent=1, ensure_ascii=False), files.RECORD)


def _form_of(record):
    return next((paper for paper in record["papers"] if paper["type"] == "Application form"), None)


def decided(record, contact_id, person_id, detail):
    """The prepared change with the decision of the CRM, or None."""
    asked = _change_id(record["client"]["client_id"], contact_id, person_id, detail)
    return next((one for one in record.get("prepared_changes", ()) if one["change_id"] == asked and one["decision"]), None)


def _change_id(client_id, contact_id, person_id, detail):
    return f"{contact_id}:{person_id or client_id}:{detail}"


def _held(record, person_id):
    """The row that holds a detail: the person, or the client."""
    return next(who for who in record["people"] if who["person_id"] == person_id) if person_id else record["client"]


def _only_if_it_fits(record, person_id, detail, old):
    if record["client"]["status"] != "Not open yet" or _held(record, person_id)[detail] != old:
        raise Refused(detail)


def practice_client(crm, file, no):
    """One of the practice applications, for the tests and the Tests page."""
    record = json.loads(files.read_text(file, files.OF_THE_SET))[no]
    del record["aml_answers"]  # they belong to the stand-in for the AML agent
    for paper in record["papers"]:
        paper["original_by_post"] = "No"  # the practice papers came with an email
    return crm.add(record, Path(file).parent / "applications" / no)


def _rowan_ackerley():
    """Read once from the files that the CRM also starts with. Only the named columns are taken, so no AML information comes along."""
    client = _read(CLIENT_RECORDS, "Clients", CLIENT)[0] | _read(CONTACT_DETAILS, "Contacts", CONTACT)[0] | {"status": "Not open yet"}
    return {"client": client, "people": _read(CLIENT_RECORDS, "People", PERSON), "papers": [], "confirmed": True}


def _read(file, sheet, columns):
    book = openpyxl.load_workbook(file, read_only=True, data_only=True)
    heading, *rows = book[sheet].iter_rows(values_only=True)
    book.close()
    places = {ours: heading.index(theirs) for theirs, ours in columns.items()}
    client = heading.index("Client ID")
    return [{ours: _plain(row[place]) for ours, place in places.items()} for row in rows if row[client] == NOT_OPEN]


def _plain(value):
    if isinstance(value, datetime):
        return f"{value:%Y-%m-%d}"
    return None if value in NOTHING_GIVEN else value
