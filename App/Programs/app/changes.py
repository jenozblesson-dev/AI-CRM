"""A change of a client's address, phone number or email address. Only a person can make it, and never the AI.

The person first chooses how they know that the client asked for it. The old value stays in the record, and a fixed message goes
to the old contact details, so that a client notices a change that somebody else asked for.
"""
import json
from datetime import date, timedelta

from app import fields, possible
from app.rules import TODAY, stamp, value as rule
from app.texts import say



def ways_of(listed):
    """The ways to know that the client asked for it, and those that also count when the email address is unknown. Their names are in texts.json."""
    return tuple(one["words"] for one in listed.confirmed_by), tuple(one["words"] for one in listed.confirmed_by if one["for_unknown_sender"] == "yes")


WAYS, FOR_UNKNOWN_SENDER = ways_of(fields.load())
KINDS = {"address": "Address", "phone": "Phone number", "email": "Email address"}
SENT_AS = {"address": ("Letter", "Letter"), "phone": ("Phone", "Text message"), "email": ("Email", "Email")}  # {detail: (how in the record, in words)}


class NotAllowed(Exception):
    """The text says why the change was not made."""


class Changes:
    def __init__(self, database, log):
        self.database, self.log = database, log
        with database.change() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS changes_waiting (id INTEGER PRIMARY KEY, client_id TEXT, person_id TEXT, new TEXT, way TEXT, who TEXT, asked_on TEXT, added_id INTEGER, state TEXT)""")
            db.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY, sent_on TEXT, client_id TEXT, send_to TEXT, words TEXT, sent_by TEXT)")

    def ways(self, client_id, sender=None):
        """How a person may know that the client asked for it. A request from an unknown email address needs a call."""
        client = self._row("clients", client_id=client_id)
        known = (client or {}).get("email") or ""
        return FOR_UNKNOWN_SENDER if sender and sender.strip().lower() != known.strip().lower() else WAYS

    def held(self, client_id, person_id):
        """What our record has now."""
        client, person = self._row("clients", client_id=client_id) or {}, self._row("people", person_id=person_id) or {}
        return {"address": person.get("address"), "phone": client.get("phone"), "email": client.get("email")}

    def _row(self, part, **where):
        return next((row for row in self.database.rows(part) if all(row[key] == value for key, value in where.items())), None)

    def check(self, client_id, person_id, new, way, sender=None):
        """Why this change cannot be made yet, or nothing."""
        if not new:
            return say("nothing_new")
        if way not in self.ways(client_id, sender):
            return say("unknown_sender") if sender and way in WAYS else say("way_needed")
        held = self.held(client_id, person_id)
        if "address" in new and not self._row("people", person_id=person_id, client_id=client_id):
            return say("whose_address")
        same = [KINDS[key] for key, value in new.items() if held[key] == value]
        return say("same_as_before", names=", ".join(same)) if same else None

    def is_second(self, client_id, new):
        """True when a second contact detail changes a short time after the first."""
        first_day = (TODAY - timedelta(rule("second_change_within_days"))).isoformat()
        names = {name: key for key, name in KINDS.items()}
        kinds = {names[row["field"]] for row in self.database.rows("changes") if row["client_id"] == client_id and row["field"] in names and row["changed_on"][:10] >= first_day}
        kinds |= {"address" for row in self.database.rows("address_changes") if row["client_id"] == client_id and (row["date_changed"] or "") >= first_day}
        return len(kinds | set(new)) > 1

    def confirmer(self, client_id):
        """The job that confirms the second change."""
        client = self._row("clients", client_id=client_id)
        return possible.HEAD if client and possible.mark(client) else rule("second_change_confirmed_by")

    def make(self, db, client_id, person_id, new, way, account, now, paper_id=None, asked_by=None):
        """Changes the record inside a running save. Each old value stays, and gets the message."""
        held = self.held(client_id, person_id)
        who = f"{asked_by}, confirmed by {account['person']}" if asked_by else account["person"]
        for key, value in new.items():
            if key == "address":
                db.execute("UPDATE people SET address = ?, address_changed_on = ? WHERE person_id = ?", (value, TODAY.isoformat(), person_id))
            else:
                db.execute(f'UPDATE clients SET "{key}" = ?, {key}_changed_on = ? WHERE client_id = ?', (value, TODAY.isoformat(), client_id))
            self.database.add_inside(db, "changes", change_id=self.database.next_id(db, "changes", "V"), client_id=client_id, field=KINDS[key], old_value=held[key], new_value=value, changed_by=who,
                                     changed_on=TODAY.isoformat(), reason=say(way), paper_id=paper_id)
            self.log.add(account, "Changed a contact detail", client_id, f"{KINDS[key]}. {say(way)}", now, db, held[key], value)
        for key in [key for key in new if held[key]] or [key for key in ("email", "phone", "address") if held[key] and key not in new][:1]:
            how, words = SENT_AS[key]
            db.execute("INSERT INTO outbox (sent_on, client_id, send_to, words, sent_by) VALUES (?, ?, ?, ?, ?)", (now, client_id, held[key], say("contact_details_changed"), account["person"]))
            self.database.add_inside(db, "contacts", contact_id=self.database.next_id(db, "contacts", "H"), client_id=client_id, date=TODAY.isoformat(), how=how, direction="To client",
                                     what_was_said=f"{words} to {held[key]}: {say('contact_details_changed')}", reason="Change of details", written_by=account["person"])

    def original_by_post(self, paper, value, account, now):
        """A person corrects if the original of a paper came by post. The old value stays."""
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE papers SET original_by_post = ? WHERE paper_id = ?", (value, paper["paper_id"]))
            name = self.database.fields.parts["papers"].fields["original_by_post"].name
            self.database.add_inside(db, "changes", change_id=self.database.next_id(db, "changes", "V"), client_id=paper["client_id"], field=name, old_value=paper["original_by_post"], new_value=value,
                                     changed_by=account["person"], changed_on=TODAY.isoformat(), paper_id=paper["paper_id"])
            self.log.add(account, "Changed a detail of a paper", paper["client_id"], f"{name}, {paper['paper_id']}", now, db, paper["original_by_post"], value, self.database.fields.paper_group(paper["type"]))

    # Waiting for the team leader

    def ask_the_team_leader(self, db, client_id, person_id, new, way, account, now, added_id=None):
        db.execute("INSERT INTO changes_waiting (client_id, person_id, new, way, who, asked_on, added_id, state) VALUES (?, ?, ?, ?, ?, ?, ?, 'Waiting')",
                   (client_id, person_id, json.dumps(new), way, account["person"], now, added_id))
        self.log.add(account, "Asked the team leader to confirm a change", client_id, ", ".join(KINDS[key] for key in new), now, db)

    def waiting(self, number=None):
        with self.database.change() as db:
            rows = [dict(row) | {"new": json.loads(row["new"])} for row in db.execute("SELECT * FROM changes_waiting WHERE state = 'Waiting' ORDER BY id")]
        return rows if number is None else next((row for row in rows if row["id"] == number), None)

    def close(self, db, number, state):
        """False when somebody was first."""
        return bool(db.execute("UPDATE changes_waiting SET state = ? WHERE id = ? AND state = 'Waiting'", (state, number)).rowcount)
