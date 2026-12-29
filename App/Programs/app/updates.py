"""What happened in the other tools, for the history of a client: the updates of the complaints agent, the client portal and core admin.

The CRM asks each tool for everything after the last number that it has. An update holds a day and one of the fixed texts below. Anything else is refused,
so no words of a client, no outcome and no amount can come in this way. An update makes no contact and no task. The keys are only in memory.
"""
import http.client
import json
import logging
import os
import re
import threading
from datetime import date
from urllib.parse import urlsplit

from app.model import settings

COMPLAINTS, PORTAL, CORE_ADMIN = "complaints", "portal", "core_admin"
NAMES = {COMPLAINTS: "the complaints agent", PORTAL: "the client portal", CORE_ADMIN: "core admin"}
KEYS = {COMPLAINTS: "FERNHAVEN_COMPLAINTS_KEY_CRM", PORTAL: "FERNHAVEN_PORTAL_KEY_CRM", CORE_ADMIN: "FERNHAVEN_CORE_ADMIN_KEY_CRM"}  # the names in the environment
TEXTS = {COMPLAINTS: ("Complaint received", "Acknowledgement sent", "Question sent, waiting for the client", "Client replied", "Waiting for a decision", "Final letter sent", "Complaint closed"),
         PORTAL: ("Registered for the portal", "Asked for money on the portal", "Portal access closed", "Portal access opened again", "Applied on the portal"),
         CORE_ADMIN: ("Account opened", "Account taken back", "Payment received", "Withdrawal requested", "Payment sent", "Payment came back", "Payment refused by the bank")}  # nothing says why something waits
ABOUT = {COMPLAINTS: ("complaint", r"CMP-\d{4,9}"), PORTAL: ("reference", r"|[A-Z]{1,3}-?\d{1,9}"), CORE_ADMIN: ("reference", r"AC\d{4}-\d{1,2}|W\d{3,6}")}  # the field with the number of the case, and its form
SEES_THE_STEPS = ("open and handler", "cases")  # what a job sees of the complaints, in rules.json
HANDLER = "Complaint handler"  # sees only own complaints, and an update does not say whose it is
EVERY, WAITS, LARGEST = 60, 4, 5_000_000  # seconds, seconds, bytes


def take_keys():
    """Reads the keys once and removes them from the environment, so that no program that the CRM starts can get them."""
    return {tool: key for tool, name in KEYS.items() if (key := os.environ.pop(name, ""))}


def visible(tool, access, job):
    """May this job see the updates of this tool?"""
    if tool == PORTAL:
        return "B" in access.groups
    if tool == CORE_ADMIN:  # the same people as for withdrawals
        return "D" in access.groups
    return access.complaints in SEES_THE_STEPS and job != HANDLER


class NotRight(Exception):
    """The list is not in the agreed form."""


def _checked(tool, one, last):
    about, form = ABOUT[tool]
    if not isinstance(one, dict) or set(one) != {"number", "client", about, "day", "update"} or type(one["number"]) is not int or any(not isinstance(one[key], str) for key in one if key != "number"):
        raise NotRight("other fields")
    if one["number"] <= last:
        raise NotRight("the numbers are not in order")
    if one["update"] not in TEXTS[tool]:
        raise NotRight("another text")
    if not re.fullmatch(form, one[about]) or not re.fullmatch(r"FW\d{4}|", one["client"]):
        raise NotRight("another number of a client or a case")
    try:
        if date.fromisoformat(one["day"]).isoformat() != one["day"]:
            raise ValueError
    except ValueError:
        raise NotRight("not a day") from None
    return one["number"], one["client"], one[about], one["day"], one["update"]


class Updates:
    def __init__(self, database, keys=()):
        self.database, self.keys, self.places = database, dict(keys), settings()["updates"]
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS updates (tool TEXT, number INTEGER, client_id TEXT, about TEXT, day TEXT, words TEXT, PRIMARY KEY (tool, number))")
            db.execute("CREATE TABLE IF NOT EXISTS updates_read (tool TEXT PRIMARY KEY, last INTEGER)")

    def of(self, client_id):
        """The newest first: [{"tool", "about", "day", "words"}]"""
        with self.database.change() as db:
            return [dict(row) for row in db.execute("SELECT tool, about, day, words FROM updates WHERE client_id = ? ORDER BY day DESC, tool, number DESC", (client_id,))]

    def start(self):
        if self.keys:
            threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        wait = threading.Event()
        while True:
            self.read_all()
            wait.wait(EVERY)

    def read_all(self):
        for tool in self.keys:
            try:
                self._read(tool)
            except (OSError, http.client.HTTPException):
                pass  # the tool is closed. The next round asks for the same number again
            except (NotRight, ValueError) as error:
                logging.warning("The updates of %s are not in the agreed form, so none was saved: %s", NAMES[tool], error if isinstance(error, NotRight) else "no list")

    def _read(self, tool):
        with self.database.change() as db:
            last = (db.execute("SELECT last FROM updates_read WHERE tool = ?", (tool,)).fetchone() or [0])[0]
        given = self._ask(tool, last)
        if given is None:
            return
        rows, end = [], last
        for one in given:
            rows.append(_checked(tool, one, end))
            end = rows[-1][0]
        if not rows:
            return
        with self.database.change() as db:  # the lines and the last number together, so nothing is lost or saved twice
            known = {row[0] for row in db.execute("SELECT client_id FROM clients")}
            db.executemany("INSERT OR IGNORE INTO updates VALUES (?, ?, ?, ?, ?, ?)", [(tool, *row) for row in rows if row[1] in known])
            db.execute("INSERT OR REPLACE INTO updates_read VALUES (?, ?)", (tool, end))

    def _ask(self, tool, last):
        """The list, or None when the tool says no."""
        place = urlsplit(self.places[tool])
        line = http.client.HTTPConnection(place.hostname, place.port, timeout=WAITS)
        try:
            line.request("GET", f"{place.path}/link/updates?after={last}", headers={"Authorization": f"Bearer {self.keys[tool]}"})
            answer = line.getresponse()
            if answer.status != 200:
                logging.warning("The CRM may not read the updates of %s (answer %s)", NAMES[tool], answer.status)
                return None
            found = json.loads(answer.read(LARGEST))
        finally:
            line.close()
        if not isinstance(found, dict) or not isinstance(found.get("updates"), list):
            raise NotRight("no list")
        return found["updates"]
