"""The link for the part behind "New clients": the records of clients whose account is not open yet, and what the part gives back.

Only this link sets the status "Open" or "Application closed". No page of the CRM has a button for it.
"""
import base64
import binascii
import hashlib
import json

from app import possible, saves
from app.changes import KINDS
from app.intake import CHECK, READ, READING, WAITING
from app.papers import TYPES
from app.rules import TODAY
from app.saving import CONFIRMED, FORM, SAVED, AlreadyDone
from app.second import as_date

WHO = {"person": "New clients"}
OF_ANOTHER_CLIENT = "belongs to another client"
STATUSES = (possible.NOT_OPEN_YET, possible.OPEN, possible.CLOSED)
NAMES = ("client_name", "full_name", "main_contact")
CONTACT_DETAILS = (*KINDS, *NAMES)  # a person confirms these in "Please check" of the CRM
NOT_HERE = {"client_id", "person_id", "status", "looked_after_by", "client_since", *(f"{key}_changed_on" for key in KINDS), *CONTACT_DETAILS}
TAKEN, CHANGED, NOT_USED = "Taken", "Changed", "Not used"


class NotFound(Exception):
    """No such client or paper, or the client never came through "New clients"."""


class Refused(Exception):
    """The client is not "Not open yet" any more, or the old value is another one."""


class Wrong(Exception):
    """The line does not fit the link. The words say why."""


class NewClientsLink:
    def __init__(self, database, saving, records, next_adviser):
        self.database, self.saving, self.intake, self.records, self.next_adviser, self.log = database, saving, saving.intake, records, next_adviser, saving.log
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS applications (id INTEGER PRIMARY KEY, client_id TEXT, application_id TEXT, opening INTEGER, status TEXT, taken_on TEXT)")
            db.execute("""CREATE TABLE IF NOT EXISTS prepared_changes (id INTEGER PRIMARY KEY, client_id TEXT, application_id TEXT, contact_id TEXT, person_id TEXT, detail TEXT, old TEXT, new TEXT,
                prepared_on TEXT, decision TEXT, used TEXT, who TEXT, opened_at TEXT, decided_at TEXT, UNIQUE (client_id, contact_id, person_id, detail, new))""")
            db.execute("CREATE TABLE IF NOT EXISTS taken_changes (id INTEGER PRIMARY KEY, client_id TEXT, line TEXT)")

    # What the part reads

    def _client(self, client_id, only_not_open=False):
        row = next((row for row in self.database.rows("clients") if row["client_id"] == client_id), None)
        if not row or row["status"] == possible.OPEN and not self._last(client_id):
            raise NotFound
        if only_not_open and row["status"] != possible.NOT_OPEN_YET:
            raise Refused
        return row

    def _last(self, client_id, db=None):
        """The last line about the status of this client, or nothing when the part never sent one."""
        if db is None:
            with self.database.change() as own:
                return self._last(client_id, own)
        row = db.execute("SELECT * FROM applications WHERE client_id = ? ORDER BY id DESC LIMIT 1", (client_id,)).fetchone()
        return dict(row) if row else None

    def came_through(self, client_id):
        """True for a client whose application was in the section, also when the account is open now."""
        return bool(self._last(client_id))

    def all(self):
        return [{"client_id": row["client_id"], "status": row["status"], "confirmed": not self.saving.not_confirmed(row["client_id"])} for row in self.database.rows("clients") if row["status"] == possible.NOT_OPEN_YET]

    def one(self, client_id, open_complaint):
        """The whole record. open_complaint: asks the complaints agent about this client, and gives True or False."""
        client, items = self._client(client_id), self.intake.all()
        last = self._last(client_id)
        return {"client": self._plain("clients", client), "people": self._rows("people", client_id), "papers": [self._paper(row, items) for row in self._of("papers", client_id)],
                "confirmed": not self.saving.not_confirmed(client_id), "contacts": [self._contact(row, items) for row in self._of("contacts", client_id)],
                "support_notes": self._rows("support_notes", client_id), "permissions": self._rows("permissions", client_id), "open_complaint": "Yes" if open_complaint(client_id) else "No",
                "possible_second_record": "Yes" if self.saving.pairs.of(client_id)[0] else "No", "prepared_changes": [self._with_its_number(one) for one in self.prepared(client_id)],
                "opened_by": last["application_id"] if last and client["status"] == possible.OPEN else None}

    def _of(self, part, client_id):
        return [row for row in self.database.rows(part) if row["client_id"] == client_id]

    def _plain(self, part, row):
        return {key: row[key] for key in self.database.fields.parts[part].fields}

    def _rows(self, part, client_id):
        return [self._plain(part, row) for row in self._of(part, client_id)]

    def _paper(self, row, items):
        item = next((one for one in items if one["id"] == row["_item"]), None)
        read = {one["key"]: one["value"] for one in (item["reading"] or {}).get("values", ()) if not one["person"] and one["value"] not in (None, "")} if item else {}
        return self._plain("papers", row) | {"read": read, "confirmed_by": self._decided_by(item)}

    @staticmethod
    def _with_its_number(change):
        """The part knows its change again by this number: the contact, the person or the client, and the detail."""
        person = change["person_id"] or None
        return change | {"change_id": f"{change['contact_id']}:{person or change['client_id']}:{change['detail']}", "person_id": person}

    def _decided_by(self, item):
        """The person who confirmed a paper that waited for one. Nothing for a paper that was saved alone."""
        if not item or item["state"] != CONFIRMED:
            return None
        with self.database.change() as db:
            row = db.execute("SELECT decided_by FROM suggestions WHERE _item = ? ORDER BY row DESC LIMIT 1", (item["id"],)).fetchone()
        return row[0] if row else None

    def _contact(self, row, items):
        """An email also has the count of its files, so that nobody writes "still missing" about a paper that has come (C3a)."""
        entry, item = self._plain("contacts", row), next((one for one in items if one["id"] == row["_item"]), None)
        if not item or not item["file"] or not item["name"].lower().endswith(".eml"):
            return entry
        note = (item["reading"] or {}).get("note") or {}
        with_it = [one for one in items if one["came_with"] == item["id"]]
        papers = {paper["paper_id"]: paper["client_id"] for paper in self.database.rows("papers")}
        held = [number if papers.get(number) == row["client_id"] else OF_ANOTHER_CLIENT for number in self.intake.files_held(item["id"]) if number]
        return entry | {"how": entry["how"] or "Email", "direction": entry["direction"] or "From client", "added_item": item["id"], "files": [one["name"] for one in with_it],
                        "files_filed": sum(one["state"] in (SAVED, CONFIRMED) for one in with_it), "files_waiting": sum(one["state"] in (CHECK, WAITING, READING, READ) for one in with_it),
                        "files_held": len(json.loads(item["held"] or "[]")), "already_held": held} | ({"what_was_said": note["text"]} if note.get("text") else {})

    def file(self, client_id, paper_id):
        self._client(client_id)
        row = next((row for row in self._of("papers", client_id) if row["paper_id"] == paper_id), None)
        place = self.intake.place_of(row["file"]) if row else None
        if not place or not place.is_file():
            raise NotFound
        return row["file"], saves.read(place)

    def _forms(self):
        """The scanned forms that wait for a person. There is no client yet."""
        return [item for item in self.intake.all() if item["state"] == CHECK and item["file"] and (item["reading"] or {}).get("type") == FORM and item["reading"].get("is_picture")]

    def forms(self):
        read = [(item, {one["key"]: one["value"] for one in item["reading"]["values"] if not one["person"]}) for item in self._forms()]
        return [{"form_id": str(item["id"]), "client_type": values.get("client_type") or None, "product": values.get("product") or None} for item, values in read]

    def form(self, form_id):
        item = next((item for item in self._forms() if str(item["id"]) == form_id), None)
        place = self.intake.place_of(item["file"]) if item else None
        if not place or not place.is_file():
            raise NotFound
        return item["file"], saves.read(place)

    # What the part gives back

    def add_paper(self, client_id, sent, now):
        """A paper that the part made, such as the page of a register. The same file again gives the same number."""
        self._client(client_id, True)
        kind, issued = _text(sent, "type"), as_date(_text(sent, "issue_date"))
        if kind not in TYPES or not issued:
            raise Wrong("type or issue_date")
        try:
            data = base64.b64decode(_text(sent, "file"), validate=True)
        except binascii.Error as error:
            raise Wrong("file") from error
        if not data.startswith(b"%PDF"):
            raise Wrong("file")
        read, mark = sent.get("read") or {}, hashlib.sha256(client_id.encode() + data).hexdigest()
        values = [{"key": key, "name": key, "value": value, "person": None, "second": None, "place": ""} for key, value in read.items()]
        file = f"{mark[:24]}.pdf"
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT p.paper_id FROM papers p JOIN added a ON a.id = p._item WHERE a.print = ?", (mark,)).fetchone()
            if before:
                return before[0]
            self.intake.folder.mkdir(parents=True, exist_ok=True)
            saves.write(self.intake.folder / file, data)
            item = db.execute("INSERT INTO added (name, file, print, who, added_at, state, reading, client_id, original) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'No')",
                              (f"{kind}.pdf", file, mark, WHO["person"], now, SAVED, json.dumps({"type": kind, "type_by_rule": kind, "is_picture": False, "values": values, "client": {"client": client_id}, "order": "", "bank_details": False}, ensure_ascii=False), client_id)).lastrowid
            paper = self.database.next_id(db, "papers", "D", 3001)
            self.database.add_inside(db, "papers", of_item=item, paper_id=paper, client_id=client_id, type=kind, issue_date=issued, added_on=TODAY.isoformat(), added_by=WHO["person"], file=file, original_by_post="No")
            self.log.add(WHO, "Filed a paper", client_id, f"{kind}, {paper}", now, db, groups=self.database.fields.paper_group(kind))
        return paper

    def add_contact(self, client_id, sent, now):
        """An entry for a message. The same number again takes the place of the first one, but never of an entry that the CRM made."""
        self._client(client_id)
        fields = self.database.fields.parts["contacts"].fields
        entry = {key: _text(sent, key) for key in ("contact_id", "date", "how", "direction", "what_was_said", "reason")}
        if not all(entry.values()) or as_date(entry["date"]) != entry["date"] or any(entry[key] not in fields[key].choices for key in ("how", "direction", "reason")):
            raise Wrong("contact entry")
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT client_id, written_by FROM contacts WHERE contact_id = ?", (entry["contact_id"],)).fetchone()
            if before and tuple(before) != (client_id, WHO["person"]):
                raise Refused
            db.execute("DELETE FROM contacts WHERE contact_id = ?", (entry["contact_id"],))
            self.database.add_inside(db, "contacts", client_id=client_id, written_by=WHO["person"], **entry)
            self.log.add(WHO, "Added a contact entry", client_id, entry["contact_id"], now, db)

    def set_status(self, client_id, sent, now):
        """The only way to "Open". The same line again changes nothing."""
        client = self._client(client_id)
        status, application, opening = _text(sent, "status"), _text(sent, "application_id"), sent.get("opening")
        if status not in STATUSES or not application or opening is not None and (type(opening) is not int or opening < 0) or status == possible.OPEN and not opening:
            raise Wrong("status, application_id or opening")
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            before = self._last(client_id, db)
            if before and (before["application_id"], before["opening"], before["status"]) == (application, opening, status):
                return
            if status == possible.OPEN and (client["status"] != possible.NOT_OPEN_YET or self.saving.not_confirmed(client_id)):
                raise Refused
            opened = {"looked_after_by": self.next_adviser(db), "client_since": TODAY.isoformat()} if status == possible.OPEN else {"looked_after_by": None, "client_since": None} if client["status"] == possible.OPEN else {}
            new = {"status": status} | opened
            db.execute(f"UPDATE clients SET {', '.join(f'{key} = ?' for key in new)} WHERE client_id = ?", (*new.values(), client_id))
            db.execute("INSERT INTO applications (client_id, application_id, opening, status, taken_on) VALUES (?, ?, ?, ?, ?)", (client_id, application, opening, status, now))
            self.log.add(WHO, "Changed the status", client_id, application, now, db, client["status"], status)

    def _held(self, client_id, person_id):
        """(the list, the name of its number, the row) that holds a detail."""
        if not person_id:
            return "clients", "client_id", self._client(client_id, True)
        row = next((row for row in self._of("people", client_id) if row["person_id"] == person_id), None)
        if not row:
            raise NotFound
        return "people", "person_id", row

    def _line(self, client_id, sent):
        self._client(client_id, True)
        line = {key: _text(sent, key) for key in ("application_id", "contact_id", "person_id", "detail")} | {key: sent.get(key) for key in ("old", "new")}
        part, own, row = self._held(client_id, line["person_id"])
        if line["detail"] not in self.database.fields.parts[part].fields or line["new"] in (None, ""):
            raise Wrong("detail or new")
        return line, part, own, row

    def prepare(self, client_id, sent, now):
        """A new contact detail or name. It waits in "Please check" until a person of New Business has decided. The same line again changes nothing."""
        line, _, _, row = self._line(client_id, sent)
        if line["detail"] not in CONTACT_DETAILS:
            raise Wrong("detail")
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            where = (client_id, line["contact_id"], line["person_id"], line["detail"], str(line["new"]))
            if db.execute("SELECT 1 FROM prepared_changes WHERE client_id = ? AND contact_id = ? AND person_id = ? AND detail = ? AND new = ?", where).fetchone():
                return
            if row[line["detail"]] != line["old"]:
                raise Refused
            db.execute("INSERT INTO prepared_changes (client_id, contact_id, person_id, detail, new, application_id, old, prepared_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*where, line["application_id"], line["old"], now))
            self.log.add(WHO, "Prepared a change", client_id, line["detail"], now, db, line["old"], line["new"])

    def take(self, client_id, sent, now):
        """Any other detail. New Business has confirmed it in the section already, so it counts at once. The old value stays in the record."""
        line, part, own, row = self._line(client_id, sent)
        who, when = _text(sent, "who"), _text(sent, "when")
        if line["detail"] in NOT_HERE or not who or not when:
            raise Wrong("detail, who or when")
        field, same = self.database.fields.parts[part].fields[line["detail"]], json.dumps(line, sort_keys=True, ensure_ascii=False)
        if field.choices and line["new"] not in field.choices or field.kind == "date" and as_date(str(line["new"])) != line["new"] or field.kind in ("money", "number") and type(line["new"]) not in (int, float):
            raise Wrong("new")
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            if row[line["detail"]] == line["new"] and db.execute("SELECT 1 FROM taken_changes WHERE client_id = ? AND line = ?", (client_id, same)).fetchone():
                return
            if row[line["detail"]] != line["old"]:
                raise Refused
            db.execute(f'UPDATE "{part}" SET "{line["detail"]}" = ? WHERE "{own}" = ?', (line["new"], row[own]))
            db.execute("INSERT INTO taken_changes (client_id, line) VALUES (?, ?)", (client_id, same))
            self._change(db, client_id, field, line["old"], line["new"], who)
            self.log.add({"person": f"{who}, in New clients"}, "Changed a detail", client_id, field.name, now, db, line["old"], line["new"], field.group)

    def _change(self, db, client_id, field, old, new, who):
        if field.group != "F":  # the list of changes has no source of wealth. The record keeps the old value for those who may see it
            self.database.add_inside(db, "changes", change_id=self.database.next_id(db, "changes", "V"), client_id=client_id, field=field.name, old_value=old, new_value=new, changed_by=who, changed_on=TODAY.isoformat(), reason="New clients")

    # The prepared changes, in "Please check"

    def prepared(self, client_id=None, waiting=False):
        with self.database.change() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM prepared_changes ORDER BY id")]
        return [row for row in rows if client_id in (None, row["client_id"]) and not (waiting and row["decision"])]

    def decide(self, number, account, used, way, now, opened_at=None):
        """used: the new value as the person confirms it, or nothing for "Not used". Gives the problem in words, or nothing. The rules CHG-02 to CHG-04 hold for a contact detail."""
        one = next((row for row in self.prepared(waiting=True) if row["id"] == number), None)
        if not one:
            raise AlreadyDone
        used = " ".join((used or "").split())
        if used:
            _, _, row = self._held(one["client_id"], one["person_id"])
            if row[one["detail"]] != one["old"]:
                raise Refused
            if one["detail"] in KINDS:
                if problem := self.saving.change_by_hand(one["client_id"], one["person_id"], {one["detail"]: used}, way, account):
                    return problem
            else:
                self._new_name(one, used, account, now)
        with self.database.change() as db:
            db.execute("UPDATE prepared_changes SET decision = ?, used = ?, who = ?, opened_at = ?, decided_at = ? WHERE id = ? AND decision IS NULL",
                       (NOT_USED if not used else TAKEN if used == one["new"] else CHANGED, used or None, account["person"], opened_at, now, number))
            if not used:
                self.log.add(account, "Did not use a prepared change", one["client_id"], one["detail"], now, db)
        return None

    def _new_name(self, one, new, account, now):
        """A corrected name also counts where the client carries the name of this person."""
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            part, own, row = self._held(one["client_id"], one["person_id"])
            changed = [(part, own, row[own], one["detail"])]
            if part == "people":
                client = self._client(one["client_id"])
                changed += [("clients", "client_id", one["client_id"], key) for key in ("client_name", "main_contact") if client[key] == one["old"]]
            for table, key, number, detail in changed:
                db.execute(f'UPDATE "{table}" SET "{detail}" = ? WHERE "{key}" = ?', (new, number))
            field = self.database.fields.parts[part].fields[one["detail"]]
            self._change(db, one["client_id"], field, one["old"], new, account["person"])
            self.log.add(account, "Changed a name", one["client_id"], field.name, now, db, one["old"], new)


def _text(sent, key):
    value = sent.get(key)
    return value.strip() if isinstance(value, str) else ""
