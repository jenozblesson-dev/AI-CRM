"""The read-only link for the other tools: each one gets only its own fields, from connections.json.

Each tool has a key of its own. The keys are in the memory of the programs, as FERNHAVEN_CRM_KEY_ and the name of the tool, and never in a
file. A tool without a key at the start gets nothing. A client whose details from a scan nobody confirmed is not given out, and
a client whose account is not open only to the part behind "New clients".
"""
import hmac
import json
import os
import re
from pathlib import Path

from app import possible

CONNECTIONS = Path(__file__).resolve().parent.parent / "connections.json"
NEW_CLIENTS = "Onboarding"  # the part behind the section "New clients". For every other tool a possible client does not exist
PORTAL = "Client portal"  # gets no list. Its key opens only the readings of its own papers (portal.py)
CORE_ADMIN = "Core admin system"
KEY = "FERNHAVEN_CRM_KEY_"


class NoKey(Exception):
    pass


class NotForThisTool(Exception):
    """Also for a list that does not exist, so that nobody learns anything from it."""


def name_of_key(tool):
    return KEY + re.sub(r"[^A-Z0-9]+", "_", tool.upper())


def take_keys():
    """Reads the keys once and removes them from the environment, so that no program that the CRM starts can get them."""
    return {name: os.environ.pop(name) for name in [name for name in os.environ if name.startswith(KEY)] if os.environ[name]}


class Link:
    def __init__(self, database, keys=()):
        said = json.loads(CONNECTIONS.read_text(encoding="utf-8"))
        self.database, self.keys = database, dict(keys)
        self.allowed = {tool: one["fields"] for tool, one in (said["tools"] | said["prepared_for"]).items() if one["fields"] != "all"} | {PORTAL: {}}

    def tool_of(self, key):
        found = [tool for tool in self.allowed if (own := self.keys.get(name_of_key(tool))) and hmac.compare_digest(own.encode(), key.encode())]
        if not found:
            raise NoKey
        return found[0]

    def rows(self, tool, part, client_id=None):
        """[{plain name of the field: value}]"""
        listed = self.database.fields.parts.get(part)
        names = self.allowed[tool].get(listed.name) if listed else None
        if not names:
            raise NotForThisTool
        fields = {key: field.name for key, field in listed.fields.items() if field.name in names}
        with self.database.change() as db:
            waits = {row[0] for row in db.execute("SELECT DISTINCT client_id FROM not_confirmed")} | (set() if tool == NEW_CLIENTS else possible.numbers(db))
        return [{name: row[key] for key, name in fields.items()} for row in self.database.rows(part) if row["client_id"] not in waits and client_id in (None, row["client_id"])]
