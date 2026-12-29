"""Copies the 40 clients into the CRM, once, from the files of Projects 2 and 3. Those files are only read.

Only the columns named here are taken. The last review, the last rating and the staff note, and the
earlier complaints, are not named, so they never enter the CRM.
"""
from datetime import datetime
from pathlib import Path

import openpyxl

from app.contacts import reason_of

PROJECTS = Path(__file__).parent.parent.parent
AML_DATA = PAPERS = PROJECTS / "Shared" / "Clients"
COMPLAINTS_DATA = PROJECTS / "Shared" / "Clients"
NOT_OPEN = {"FW1016"}  # its application is not finished

ID = {"Client ID": "client_id"}
CLIENT = ID | {"Client name": "client_name", "Client type": "client_type", "Product": "product", "Client since": "client_since"}
CLIENT_MORE = {"Regulated firm?": "regulated", "Country": "country", "Amount (pounds)": "amount", "How we met": "how_met",
               "Source of wealth (as told by the client)": "source_of_wealth"}
CONTACT_DETAILS = ID | {"Main contact": "main_contact", "Email address": "email", "Phone number": "phone", "Prefers": "prefers"}
PERSON = ID | {"Person ID": "person_id", "Role": "role", "Full name": "full_name", "Date of birth": "date_of_birth", "Address": "address"}
PERSON_MORE = {"Nationality": "nationality", "Country": "country", "Share owned (%)": "share_owned", "Job": "job"}
PAPER = ID | {"Document ID": "paper_id", "Person ID": "person_id", "Document": "type", "Issue date": "issue_date",
              "Expiry date": "expiry_date", "File": "file"}
HISTORY = {
    "Contacts": ("contacts", ID | {
        "Contact ID": "contact_id", "Date": "date", "How": "how", "Direction": "direction", "What was said or sent": "what_was_said",
        "Call back promised for": "call_back_promised_for", "Call back made on": "call_back_made_on",
        "Answered after (seconds)": "answered_after"}),
    "Withdrawals": ("withdrawals", ID | {
        "Withdrawal ID": "withdrawal_id", "Product": "product", "Amount asked for (pounds)": "amount_asked", "Date asked": "date_asked",
        "Same-day payment?": "same_day", "Time approved": "time_approved", "Date paid": "date_paid",
        "Amount paid (pounds)": "amount_paid", "Status": "status", "Note": "note"}),
    "Transfers": ("transfers", ID | {
        "Transfer ID": "transfer_id", "In or out": "in_or_out", "Amount (pounds)": "amount", "Full papers received": "papers_received",
        "Date finished": "date_finished", "Status": "status", "Last update sent to client": "last_update"}),
    "Charges": ("charges", ID | {
        "Charge ID": "charge_id", "Service": "service", "Date taken": "date_taken", "Amount (pounds)": "amount",
        "Did the client ask for the service?": "client_asked", "Note": "note"}),
    "Address changes": ("address_changes", ID | {
        "Change ID": "address_change_id", "New address": "new_address", "Date asked": "date_asked", "Date changed": "date_changed"}),
}


class AlreadyCopied(Exception):
    pass


def _read(file, sheet, columns):
    """The rows of one sheet, with only the named columns. An empty cell stays empty."""
    book = openpyxl.load_workbook(file, read_only=True, data_only=True)
    heading, *rows = book[sheet].iter_rows(values_only=True)
    book.close()
    places = {ours: heading.index(theirs) for theirs, ours in columns.items()}
    return [{ours: _plain(row[place]) for ours, place in places.items()} for row in rows if row[0]]


def _plain(value):
    return f"{value:%Y-%m-%d}" if isinstance(value, datetime) else value


def copy_once(database, aml_data=AML_DATA, complaints_data=COMPLAINTS_DATA):
    """All or nothing. The files are read first, so that a missing file leaves the CRM empty."""
    records, extra = aml_data / "client-records.xlsx", complaints_data / "extra-clients.xlsx"
    clients = _read(records, "Clients", CLIENT | CLIENT_MORE) + _read(extra, "Clients", CLIENT)
    details = {row["client_id"]: row for row in _read(complaints_data / "client-contacts.xlsx", "Contacts", CONTACT_DETAILS)}
    found = {
        "clients": [row | details[row["client_id"]] | {"status": "Not open yet" if row["client_id"] in NOT_OPEN else "Open"} for row in clients],
        "people": _read(records, "People", PERSON | PERSON_MORE) + _read(extra, "People", PERSON),
        "papers": _read(records, "Documents", PAPER),
    }
    for sheet, (part, columns) in HISTORY.items():
        found[part] = _read(complaints_data / "client-history.xlsx", sheet, columns)
    for row in found["papers"]:
        row["original_by_post"] = "Not recorded"
    for change in found["address_changes"]:  # the last change of an address
        for person in found["people"]:
            if person["client_id"] == change["client_id"] and person["address"] == change["new_address"]:
                person["address_changed_on"] = change["date_changed"]
    for row in found["contacts"]:  # the old records have no reason
        row["reason"] = reason_of(row["what_was_said"])
    with database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM clients").fetchone():
            raise AlreadyCopied("The clients were already copied")
        for part, rows in found.items():
            for row in rows:
                database.add_inside(db, part, **row)
