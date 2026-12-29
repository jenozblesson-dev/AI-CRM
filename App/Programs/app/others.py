"""What the Ask box reads in the other tools. The fields are in fields.json, under "other_sources". Nothing of it is kept in the CRM.

Who may see it: group G (AML information) for the AML team, group H (complaints) by job, N (applications) for everyone who sees possible clients, and J (connections) for everyone.
A new source needs no code: its fields go into fields.json, with its SQLite file and a table that has the source's key and the keys of its fields.
"""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from app.neighbours import Neighbour, NotOpen
from app.records import Hidden, OnePersonAtATime
from app.texts import say

HERE = Path(__file__).resolve().parent.parent
AML, COMPLAINTS, DOCUMENTS, APPLICATIONS = "aml", "complaints", "documents", "applications"
FOR_EVERYONE = ("Application in progress", "Application closed", "Open")  # the simple status. The stages are only for the teams that work on an application
WHOLE_CASES = ("cases", "personal data")  # these people see every field of the complaints that they may open
SEEN = {"open and handler": {"client_id", "open", "handler"}, "open": {"client_id", "open"}}  # and these only that there is one
EVERYONE = "J"
WORK_LIST = {"on_work_list", "reasons", "review_status", "who_decides"}  # the AML agent knows these only after its first check
TOOLS = {COMPLAINTS: ("complaints agent", "list of complaints")}  # a later tool with a list of its own is added here


def connections(file=HERE / "connections.json", listed=None):
    """One row for each field or document that a tool uses."""
    said, rows = json.loads(Path(file).read_text(encoding="utf-8")), []
    whole = {part.name: [field.name for field in part.fields.values()] for part in listed.parts.values()}
    for tool, one in said["tools"].items():
        ours = one["fields"] == "all"
        for part, names in (whole if ours else one["fields"]).items():
            who = said["who_may_change"][part]
            does = "Uses it" if not ours else "Keeps it, and nobody changes it" if who.startswith("Nobody") else "Keeps it, and it is changed here"
            rows += [{"tool": tool, "about": name, "kind": "Field", "does": does, "part": part, "who_may_change": f"{who}, in the CRM" if not who.startswith("Nobody") else who} for name in names]
        for number in said["documents"] if one["documents"] == "all" else one["documents"]:
            rows.append({"tool": tool, "about": f"Document {number} {said['documents'][number]}", "kind": "Document", "part": None, "who_may_change": None,
                         "does": "Answers questions from it" if one["documents"] == "all" else "Its rules come from it"})
    return rows


class Others:
    def __init__(self, fields, neighbours=None):
        self.fields, self.neighbours = fields, neighbours or {tool: Neighbour(tool) for tool in (AML, COMPLAINTS, DOCUMENTS)}

    def visible(self, part, access):
        """The fields of this source that the person may see."""
        def sees(field):
            if field.group == "G":
                return access.aml
            if field.group == "H":
                return access.complaints in WHOLE_CASES or field.key in SEEN.get(access.complaints, ())
            if field.group == "N":
                return access.possible != "nothing"
            return field.group == EVERYONE or field.group in access.groups
        return [field.key for field in self.fields.others[part].fields.values() if sees(field)]

    def rows(self, part, access, client_id=None):
        """The records of this source that the person may see, with only the fields that they may see."""
        visible = self.visible(part, access)
        if not visible:
            raise Hidden(part)
        of_clients = "client_id" in self.fields.others[part].fields
        if of_clients and access.one_at_a_time and not client_id:
            raise OnePersonAtATime(part)
        found = self._read(part, access, client_id if of_clients else None)
        return [{key: row.get(key) for key in visible} for row in found if not (of_clients and client_id) or row["client_id"] == client_id]

    def _read(self, part, access, client_id):
        if part == COMPLAINTS:
            rows = self.neighbours[part].ask(name=access.name, level=access.complaints if access.complaints in WHOLE_CASES else "open", client=client_id)
            return rows if access.complaints in WHOLE_CASES else [row for row in rows if row["open"] == "Yes"]
        if part == AML:
            return self.neighbours[part].ask(client=client_id)
        if part == APPLICATIONS:
            rows = self.neighbours[part].ask(name=access.name)
            return rows if access.possible == "all" else [row | {"status": row["status"] if row["status"] in FOR_EVERYONE else FOR_EVERYONE[0]} for row in rows]
        if part == "connections":
            return connections(listed=self.fields)
        return self._table(part)

    def not_started(self, part, keys, access, nothing_found):
        """The message when the tool behind this source has made no entry at all, or nothing. keys: the fields that the search needs. It says nothing about single records."""
        if part == AML and keys & WORK_LIST:
            return say("aml_not_checked_yet") if all(row["on_work_list"] is None for row in self._read(AML, access, None)) else ""
        if part in TOOLS and nothing_found and not self.neighbours[part].ask(name=access.name, level="open", client=None):
            return say("tool_not_started_yet", tool=TOOLS[part][0], list=TOOLS[part][1])
        return ""

    def _table(self, part):
        file = HERE / (self.fields.others[part].file or "")
        try:
            with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                columns = ", ".join(f'"{key}"' for key in self.fields.others[part].fields)
                return [dict(row) for row in db.execute(f'SELECT {columns} FROM "{part}"')]
        except sqlite3.Error as error:
            raise NotOpen(part) from error

    def document_answer(self, question, team):
        """The company assistant's own answer: its text and its sources."""
        return self.neighbours[DOCUMENTS].ask(question=question, team=team)
