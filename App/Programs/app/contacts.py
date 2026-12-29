"""Contact entries and tasks: saving them from a note, an email or by hand, closing a promised call back, and who may change a task."""
import re

from app.notes import is_call
from app.pages import day as in_words
from app.rules import TODAY, stamp
from app.second import as_date
from app.texts import say

OPEN, DONE = "Open", "Done"
NEW_BUSINESS = "New Business"  # a task of this team belongs to everyone in it
TEAM_LEADER = "Customer Services team leader"

# The reason of a contact that was copied from the old records, by plain words. The first one that fits counts
OLD_REASONS = (("Portal sign-in", r"sign in to the client portal"), ("Change of details", r"phone number|new bank account|adding a bank account"), ("Account value", r"value of the account"), ("Paper statements", r"paper statements"),
               ("Yearly statement", r"(yearly|pension) statement"), ("Transfer", r"move an old pension"), ("Product question", r"\bISA\b(?!.*same day)"), ("Withdrawal", r"withdrawal|same day|where the payment"))


def reason_of(text):
    return next((reason for reason, words in OLD_REASONS if re.search(words, text or "")), "Other")


def is_reply(what):
    """The task to answer an email or a letter, which code makes."""
    return what in {say("task_reply", how=how) for how in ("email", "letter", "secure message")}


def _tasks(listed):
    return f"{len(listed)} task{'' if len(listed) == 1 else 's'}"


def _added(listed):
    return f"Added {_tasks(listed)}"


class AlreadyDone(Exception):
    """Somebody was faster."""


class Contacts:
    def __init__(self, database, log):
        self.database, self.log = database, log
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS alerts_seen (added_id INTEGER PRIMARY KEY, seen_by TEXT, seen_on TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS news (id INTEGER PRIMARY KEY, task_id TEXT, owner TEXT, given_by TEXT, day TEXT)")

    def keep(self, db, client, words, note, writer, came_from, of_item, owner=None, to_reply=True):
        """Before a person has confirmed a note or an email: only the client, the date and the own words. The task to reply comes from code, so it does not wait. Gives the numbers, so that save() fills in the same entry. to_reply: false for a possible client, whom New Business answers in the section."""
        contact = self.database.next_id(db, "contacts", "H")
        self.database.add_inside(db, "contacts", of_item=of_item, contact_id=contact, client_id=client, date=note.get("day") or TODAY.isoformat(), what_was_said=words, written_by=writer)
        reply = next((one for one in note["tasks"] if one["what"] == say("task_reply", how=note["how"].lower()) and one["due"]), None) if to_reply else None
        return {"contact": contact, "task": self.task(db, client, reply["what"], owner or writer, reply["due"], came_from, of_item, writer) if reply else None}

    def _fill_in(self, db, client, kept, entry, tasks):
        """The confirmed entry takes the place of the own words. The task to reply stays the same one, also when it was done in between. Gives the tasks that are still to be added."""
        db.execute(f"UPDATE contacts SET {', '.join(f'{key} = ?' for key in entry)} WHERE contact_id = ?", (*entry.values(), kept["contact"]))
        if not kept["task"]:
            return tasks
        what = db.execute("SELECT what FROM tasks WHERE task_id = ?", (kept["task"],)).fetchone()[0]
        same = next((one for one in tasks if one["what"] == what), None)
        if same:
            db.execute("UPDATE tasks SET client_id = ?, due = ? WHERE task_id = ?", (client, same["due"], kept["task"]))
        else:
            db.execute("UPDATE tasks SET _hidden = 1 WHERE task_id = ?", (kept["task"],))
        return [one for one in tasks if one is not same]

    def save(self, db, client, note, writer, came_from, of_item=None, day=None, owner=None):
        """The entry and its tasks, inside a running save. note["closed"] then says which promises it closed, so that Undo can open them again. owner: who gets the tasks, when it is not the writer. Gives the words for the list."""
        owner = owner or writer
        if note.get("only_tasks"):  # an order in the Ask box, such as "Remind me on Friday to call Harriet", is no contact
            for one in note["tasks"]:
                self.task(db, client, one["what"], owner, one["due"], came_from, of_item, writer)
            return _added(note["tasks"])
        note["closed"] = self._close_promises(db, client, note["reason"]) if note["called_back"] and note["direction"] == "To client" and note["how"] == "Phone" else {"contacts": [], "tasks": []}
        promised = min((one["due"] for one in note["tasks"] if is_call(one["what"])), default=None)
        entry = {"client_id": client, "date": day or TODAY.isoformat(), "how": note["how"], "direction": note["direction"], "what_was_said": note["what_was_said"] + (f" {say('passed_on', date=in_words(note['passed'][:10]))}" if note.get("passed") else ""),
                 "reason": note["reason"], "for_client": note.get("for_client") or None, "call_back_promised_for": promised, "written_by": writer}
        tasks = note["tasks"]
        if note.get("kept"):
            tasks = self._fill_in(db, client, note["kept"], entry, tasks)
        else:
            self.database.add_inside(db, "contacts", of_item=of_item, contact_id=self.database.next_id(db, "contacts", "H"), **entry)
        for one in tasks:
            self.task(db, client, one["what"], owner, one["due"], came_from, of_item, writer)
        return "Added a contact entry" + (f" and {_tasks(note['tasks'])}" if note["tasks"] else "")

    def task(self, db, client, what, owner, due, came_from, of_item=None, given_by=None):
        """given_by: who made the task, when it is not the owner. The owner then sees it under "News"."""
        number = self.database.next_id(db, "tasks", "K")
        self.database.add_inside(db, "tasks", of_item=of_item, task_id=number, client_id=client, what=what, owner=owner, due=due, status=OPEN, came_from=came_from)
        self._news(db, number, owner, given_by or owner)
        return number

    @staticmethod
    def _news(db, number, owner, given_by):
        if owner != given_by:
            db.execute("INSERT INTO news (task_id, owner, given_by, day) VALUES (?, ?, ?, ?)", (number, owner, given_by, TODAY.isoformat()))

    # Promised call backs

    def _close_promises(self, db, client, reason):
        """The open promises about the same thing. When none is about it, but all open ones are about one other thing, those."""
        rows = [dict(row) for row in db.execute("SELECT contact_id, reason, _item FROM contacts WHERE client_id = ? AND _hidden IS NULL AND call_back_promised_for IS NOT NULL AND call_back_made_on IS NULL", (client,))]
        same = [row for row in rows if row["reason"] == reason] or (rows if len({row["reason"] for row in rows}) == 1 else [])
        for row in same:
            db.execute("UPDATE contacts SET call_back_made_on = ? WHERE contact_id = ?", (TODAY.isoformat(), row["contact_id"]))
        items = {row["_item"] for row in same if row["_item"]}
        tasks = [row["task_id"] for row in db.execute("SELECT task_id, what, _item FROM tasks WHERE client_id = ? AND status = ? AND _hidden IS NULL", (client, OPEN)) if row["_item"] in items and is_call(row["what"])]
        for task in tasks:
            db.execute("UPDATE tasks SET status = ? WHERE task_id = ?", (DONE, task))
        return {"contacts": [row["contact_id"] for row in same], "tasks": tasks}

    def open_again(self, db, closed):
        for contact in closed["contacts"]:
            db.execute("UPDATE contacts SET call_back_made_on = NULL WHERE contact_id = ?", (contact,))
        for task in closed["tasks"]:
            db.execute("UPDATE tasks SET status = ? WHERE task_id = ?", (OPEN, task))

    def same_before(self, client, reason):
        """(how many contacts from this client had this reason, today's included, and the day of the first one)"""
        found = [row["date"] for row in self.database.rows("contacts") if row["client_id"] == client and row["reason"] == reason and row["direction"] == "From client"]
        return len(found), min(found, default=None)

    # By hand, without the AI

    def by_hand(self, client, sent, account, now):
        """sent: the boxes of the form. Gives the problem in words, or nothing."""
        fields, sent = self.database.fields.parts["contacts"].fields, {key: " ".join(str(value).split()) for key, value in sent.items()}
        day, due = as_date(sent["date"]), as_date(sent["due"])
        complete = day and day <= TODAY.isoformat() and sent["what_was_said"] and all(sent[key] in fields[key].choices for key in ("how", "direction", "reason"))
        if not complete or sent["task"] and not due or sent["due"] and not sent["task"]:
            return say("contact_incomplete")
        note = {key: sent[key] for key in ("how", "direction", "reason", "what_was_said", "for_client")} | {"tasks": [{"what": sent["task"], "due": due}] if sent["task"] else [], "called_back": sent.get("called_back") == "yes"}
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            done = self.save(db, client, note, account["person"], f"Written by {account['name']}", day=day)
            self.log.add(account, "Contact by hand", client, done, now, db)
        return None

    def task_by_hand(self, client, what, due, account, now):
        what, day = " ".join(what.split()), as_date(due)
        if not what or not day:
            return say("task_incomplete")
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            self.task(db, client, what, account["person"], day, f"Written by {account['name']}")
            self.log.add(account, "Task by hand", client, f"{what}, due {day}", now, db)
        return None

    # Tasks

    def may_change(self, task, account):
        return account["job"] == TEAM_LEADER or self.owns(task, account)

    def owns(self, task, account):
        return task["owner"] == account["person"] or task["owner"] == NEW_BUSINESS and NEW_BUSINESS in account["job"]

    def tasks(self, account):
        """The open tasks of this person, and all of them for the team leader. The earliest first."""
        return sorted((row for row in self.database.rows("tasks") if row["status"] == OPEN and self.may_change(row, account)), key=lambda row: (row["due"] or "", row["task_id"]))

    def find_task(self, number):
        return next((row for row in self.database.rows("tasks") if row["task_id"] == number), None)

    def change_task(self, task, account, now, **new):
        """new: status, due or owner. A call that is done also closes the promise of its own contact."""
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            for key, value in new.items():
                db.execute(f'UPDATE tasks SET "{key}" = ? WHERE task_id = ?', (value, task["task_id"]))
            if new.get("owner", task["owner"]) != task["owner"]:
                self._news(db, task["task_id"], new["owner"], account["person"])
            if new.get("status") == DONE and task["_item"] and is_call(task["what"]):
                db.execute("UPDATE contacts SET call_back_made_on = ? WHERE _item = ? AND call_back_promised_for IS NOT NULL AND call_back_made_on IS NULL", (TODAY.isoformat(), task["_item"]))
            names = self.database.fields.parts["tasks"].fields
            for key, value in new.items():
                self.log.add(account, "Task changed", task["client_id"], f"{task['task_id']}, {names[key].name}", now, db, task[key], value)

    # Danger

    def seen(self, item, account, now):
        with self.database.change() as db:
            db.execute("INSERT OR IGNORE INTO alerts_seen VALUES (?, ?, ?)", (item["id"], account["person"], now))
            self.log.add(account, "Read an urgent alert", item["client_id"], item["name"], now, db)

    def alerts(self, items):
        """The notes and emails in which somebody may be in danger, until the team leader has read the alert."""
        with self.database.change() as db:
            seen = {row[0] for row in db.execute("SELECT added_id FROM alerts_seen")}
        return [one for one in items if one["id"] not in seen and one["state"] != "Undone" and ((one["reading"] or {}).get("note") or {}).get("danger")]
