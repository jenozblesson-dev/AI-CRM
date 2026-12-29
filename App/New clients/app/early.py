"""The rest of a scanned form, read while the scan waits for a person in the CRM. So a person opens one form once, and not twice.

At that time there is no client yet, so the form has the number of its file in the CRM. Afterwards it is known again by its content. What was read
is kept only until then: as soon as the application has the values, or the form is not used, it is deleted here.
"""
import hashlib
import json
import re
from dataclasses import dataclass, field

from app import checking, files, form, gate, reading

EVERY_PART = {"product": form.ISA, "client_type": "Company"}  # a person can still put the product and the type right, so every part is read. Which ones count is decided when they are used
A_NUMBER = re.compile(r"[\w-]{1,40}")


def make(database):
    with database.change() as db:
        db.execute("CREATE TABLE IF NOT EXISTS early_forms (form_id TEXT PRIMARY KEY, print TEXT, client TEXT, found TEXT, answers TEXT, who TEXT, opened_at TEXT, decided_at TEXT)")


@dataclass
class Early:
    """answers: what a person chose in the CRM, {part of the form: value}. A value is None where the form is empty."""
    form_id: str = None
    read: reading.Read = None
    answers: dict = field(default_factory=dict)
    who: str = None
    times: tuple = None


@dataclass
class _KeptPictures:
    """Stands where a form.Paper stands when the form was just read."""
    parts: object
    form_id: str
    is_picture = True

    def picture_of(self, key):
        file = picture_of(self.parts, self.form_id, key)
        return files.read(file, files.PICTURE) if file.exists() else None


def picture_of(parts, form_id, key):
    return parts.pictures / f"early-{form_id}-{key}.png"


def _print(file):
    return hashlib.sha256(files.read(file, files.PAPER)).hexdigest()


def _rows(parts):
    with parts.database.change() as db:
        return [dict(row) for row in db.execute("SELECT * FROM early_forms")]


def _for_client(parts, row, client):
    """What was read, only with the parts that this product and client type need."""
    found, client = json.loads(row["found"]), EVERY_PART | {key: client[key] for key in EVERY_PART if client.get(key)}
    details = {key: value if reading.is_needed(key, client) else None for key, value in found["details"].items()}
    differences = [reading.Difference(*one) for one in found["differences"] if reading.is_needed(one[0], client)]
    return reading.Read(details, differences, seconds=found["seconds"], paper=_KeptPictures(parts, row["form_id"]))


# Reading, before the scan is confirmed

def read(parts, given):
    """Reads a waiting form once. A form with an order to the AI, or that is not ours, has no values here. It is looked at when there is an application."""
    form_id = given["form_id"]
    if not A_NUMBER.fullmatch(form_id) or any(row["form_id"] == form_id for row in _rows(parts)):
        return
    file = parts.crm.waiting_form(form_id)
    try:
        found = parts.read(file, {"client_id": form_id} | EVERY_PART, parts.ask, [])
    except form.NotTheForm:
        found = None
    kept = None
    if found and not found.orders:
        kept = dict(details=found.details, differences=[[one.key, one.by_model, one.by_second] for one in found.differences], seconds=found.seconds)
        files.make_folder(parts.pictures, files.PICTURE)
        for one in _to_check(parts, found) if found.paper.is_picture else ():
            files.save(picture_of(parts, form_id, one.key), found.paper.picture_of(one.key), files.PICTURE)
    with parts.database.change() as db:
        db.execute("INSERT INTO early_forms (form_id, print, client, found, answers) VALUES (?, ?, ?, ?, '{}')",
                   [form_id, _print(file), json.dumps({key: given.get(key) for key in EVERY_PART}), json.dumps(kept, ensure_ascii=False)])


def _to_check(parts, found):
    return found.differences if gate.may_work_alone(parts, gate.READING) else reading.all_to_check(found)


# The page of the CRM

def _open_values(parts, row):
    return _to_check(parts, _for_client(parts, row, json.loads(row["client"]))) if row["found"] != "null" else []


def values(parts, form_id):
    """What a person must decide about this form, with what they chose before. None while it is not read."""
    row = next((row for row in _rows(parts) if row["form_id"] == form_id), None)
    if not row:
        return None
    answers, names = json.loads(row["answers"]), parts.database.fields.parts["form_details"].fields
    return [dict(key=one.key, name=names[one.key].name, choices=reading.words_for(one.key), picture=f"/form/{form_id}/{one.key}" if picture_of(parts, form_id, one.key).exists() else None,
                 readings=[reading.shown(one.key, answers[one.key]) or ""] if one.key in answers else [one.by_model or checking.NOTHING, one.by_second or checking.NOTHING])
            for one in _open_values(parts, row)]


def answer(parts, form_id, given, seconds, account):
    """given: {part of the form: words}. The same click in the CRM confirms its own values, so all of them are kept together, or none. A second click counts in place of the first."""
    row = next(row for row in _rows(parts) if row["form_id"] == form_id)
    chosen = {}
    for one in _open_values(parts, row):
        if one.key not in given:
            raise checking.NotPossible(f"Please look at this part of the form too: {parts.database.fields.parts['form_details'].fields[one.key].name}.")
        chosen[one.key] = checking.value_of(parts, one.key, given[one.key])
    now = parts.clock()
    with parts.database.change() as db:
        db.execute("UPDATE early_forms SET answers = ?, who = ?, opened_at = ?, decided_at = ? WHERE form_id = ?",
                   [json.dumps(chosen, ensure_ascii=False), account["person"], parts.moment(now - seconds), parts.moment(now), form_id])


# When there is an application

def take(parts, client, file):
    """What was read early of this file, or None. A form with an order, or that is not ours, is read again, because a person is asked about it now."""
    rows = _rows(parts)
    if not rows:
        return None
    row = next((row for row in rows if row["print"] == _print(file)), None)
    if row and row["found"] == "null":
        forget(parts, [row["form_id"]])
        return None
    return Early(row["form_id"], _for_client(parts, row, client), json.loads(row["answers"]), row["who"], (row["opened_at"], row["decided_at"])) if row else None


def forget(parts, form_ids, db=None):
    if db is None:
        with parts.database.change() as own:
            forget(parts, form_ids, own)
        return delete_pictures(parts, form_ids)
    db.executemany("DELETE FROM early_forms WHERE form_id = ?", [[one] for one in form_ids])


def delete_pictures(parts, form_ids):
    for one in form_ids:
        for file in parts.pictures.glob(f"early-{one}-*.png"):
            files.delete(file, files.PICTURE)


def forget_unused(parts, waiting):
    """Forms that no longer wait in the CRM, and that did not become the form of an application in this round."""
    still = {given["form_id"] for given in waiting}
    if unused := [row["form_id"] for row in _rows(parts) if row["form_id"] not in still]:
        forget(parts, unused)
