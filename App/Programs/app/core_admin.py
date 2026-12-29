"""What core admin reads from the CRM before it approves or sends anything: one list of all clients whose account is open.

It is always the whole list, so no question names a client. It holds nothing about papers, tasks or AML. Core admin is told "not ready" when the CRM cannot say whether a complaint is open.
"""
import threading

from app import passing, possible
from app.changes import KINDS
from app.intake import CHECK
from app.neighbours import NotOpen
from app.others import COMPLAINTS
from app.saving import PERMISSIONS, may_speak

EVERY, TOO_OLD = 60, 180  # seconds
CLIENT = ("client_id", "client_name", "client_type", "product", "main_contact", "email", "email_changed_on", "phone", "phone_changed_on")
PERSON = ("person_id", "role", "full_name", "date_of_birth")


class NotReady(Exception):
    """The complaints agent gave no answer for some minutes, so nobody can say that no complaint is open."""


class CoreAdmin:
    def __init__(self, database, saving, support, others):
        self.database, self.saving, self.support, self.others = database, saving, support, others
        self.open_there, self.asked_at = set(), None

    def start(self):
        def every():
            wait = threading.Event()
            while True:
                self.refresh()
                wait.wait(EVERY)
        threading.Thread(target=every, daemon=True).start()

    def refresh(self):
        """Asked beside the pages, because the complaints agent can take longer than core admin waits."""
        at = self.saving.clock()
        try:
            rows = self.others.neighbours[COMPLAINTS].ask(name="", level="open", client=None)
        except NotOpen:
            return
        except Exception as error:  # the next minute tries it again, and the last answer grows old
            print(f"The open complaints for core admin: {type(error).__name__}")
            return
        self.open_there, self.asked_at = {row["client_id"] for row in rows if row.get("open") == "Yes"}, at

    def _open_complaints(self):
        """Also a complaint that still waits here."""
        if self.asked_at is None or self.saving.clock() - self.asked_at > TOO_OLD:
            raise NotReady
        here = [item for item in self.saving.intake.all() if passing.unhappy(item) or passing.asks(item) and item["state"] == CHECK]
        return self.open_there | {client for item in here for client in (item["client_id"], (item["reading"].get("client") or {}).get("client")) if client}

    def whole(self):
        complaints, rows = self._open_complaints(), {}
        for part in ("people", "support_notes", "permissions", "changes"):
            for row in self.database.rows(part):
                rows.setdefault((part, row["client_id"]), []).append(row)
        prepared, papers = {}, {}
        for one in self.support.waiting():
            prepared.setdefault(one["client_id"], []).append({"what_we_do": one["support"], "confirmed": False})
        for item in self.saving.intake.all():
            if item["state"] == CHECK and item["reading"]["type"] in PERMISSIONS and (client := (item["reading"]["client"] or {}).get("client")):
                papers.setdefault(client, []).append({"full_name": may_speak(item["reading"]), "kind": PERMISSIONS[item["reading"]["type"]], "confirmed": False})
        found = []
        for client in self.database.rows("clients"):
            number = client["client_id"]
            if client["status"] != possible.OPEN or self.saving.not_confirmed(number):
                continue

            def before(key, number=number):
                """The value before the newest change."""
                return next((row["old_value"] for row in reversed(rows.get(("changes", number), [])) if row["field"] == KINDS[key]), None)
            found.append({key: client[key] for key in CLIENT} | {
                "email_before": before("email"), "phone_before": before("phone"), "letters_paused_until": None, "open_complaint": number in complaints,
                "people": [{key: row[key] for key in PERSON} for row in rows.get(("people", number), [])],
                "support_notes": [{"what_we_do": row["support"], "confirmed": True} for row in rows.get(("support_notes", number), [])] + prepared.get(number, []),
                "permissions": [{"full_name": row["person"], "kind": row["kind"], "confirmed": True} for row in rows.get(("permissions", number), [])] + papers.get(number, [])})
        return {"clients": found}
