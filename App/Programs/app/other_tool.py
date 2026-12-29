"""Runs inside a process of its own, with the code of another tool, and answers one line with one line.

The CRM starts it (neighbours.py). It copies the other tool's own data to a temporary folder and reads only the copy, so the other tool's
files never change. It uses the other tool's code, so each answer follows the same rules as that tool itself.

python other_tool.py <which tool> <folder with its code> <folder with its data> <address of Ollama> <AI model>
"""
import json
import shutil
import sqlite3
import sys
import tempfile
import urllib.error
from contextlib import closing
from pathlib import Path

DATABASES = {"complaints": ["complaints.db"], "aml": ["aml.db"], "documents": ["library.db", "passages/chroma.sqlite3"]}


class Copy:
    """A temporary copy of the data, made again when the data changed."""
    def __init__(self, tool, data):
        self.tool, self.data, self.seen, self.place, self.opened = tool, Path(data), None, None, None

    def folder(self):
        """The folder of the newest copy."""
        files = [self.data / f"{name}{end}" for name in DATABASES[self.tool] for end in ("", "-wal")]
        now = [(str(file), file.stat().st_mtime_ns, file.stat().st_size) for file in files if file.exists()]
        if now != self.seen or not self.place:
            place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
            if self.tool == "documents":  # the search index, next to its database
                shutil.copytree(self.data / "passages", Path(place.name) / "passages", ignore=shutil.ignore_patterns("*.sqlite3*"))
            for name in DATABASES[self.tool]:
                if (self.data / name).exists():
                    self._copy(self.data / name, Path(place.name) / name)
            self.seen, self.place, self.opened = now, place, None
        return Path(self.place.name)

    @staticmethod
    def _copy(file, to):
        with closing(sqlite3.connect(f"{file.resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as there, closing(sqlite3.connect(to)) as here:
            there.backup(here)

    def open(self, make):
        """What the other tool's code makes of the copy. Kept until the data changes."""
        folder = self.folder()
        self.opened = self.opened or make(folder)
        return self.opened


# The complaints agent: every complaint that this person can open there

def complaints(copy, code, asked):
    from app import accounts, cases, clients, decisions, main

    def make(folder):
        data = code / "data"
        known = clients.Clients(main.SHARED_CLIENTS, [data / "extra-clients.xlsx"], [data / "client-contacts.xlsx"])
        no_history = type("NoHistory", (), {"history": None, "rules": {}})()  # only a new suggestion needs it, and nothing is suggested here
        names = {row[0]: row[1] for row in accounts.staff_list(data / "complaints-staff.xlsx", main.SHARED_STAFF)}
        all_cases = cases.Cases(folder / "complaints.db", known, None, main.TODAY, None, no_history)
        return all_cases, decisions.Decisions(all_cases, names), names

    all_cases, choices, names = copy.open(make)
    name, level = asked["name"], asked["level"]

    def sees(case):
        if level == "cases":
            return name in main.SEES_ALL or case["handler"] == name or choices.may_open(name, case)
        return level == "open" or level == "personal data" and case["personal_data"] in ("yes", "unclear")

    text = lambda day: day.isoformat() if day else None  # noqa: E731
    return [{"complaint": case["number"], "client_id": case["client"], "open": "No" if case["status"] in cases.DONE else "Yes", "handler": names.get(case["handler"]),
             "subject": case["subject"], "client_wrote": "\n\n".join([case["text"], *(more["text"] for more in case["more"])]), "type": case["kind"] or None, "received": text(case["arrived"].date()), "status": case["status"],
             "next_step": case["next"] or None, "next_deadline": text(case["next_day"]), "final_response_by": text(case["final_response_by"]), "closed_on": text(case["closed_on"] or case["letter_sent"])}
            for case in all_cases.complaints() if sees(case) and (not asked.get("client") or case["client"] == asked["client"])]


# The AML agent: the last rating and the reviews, as its work list shows them

def aml(copy, code, asked):
    from app import checks, main, records, store

    kept = copy.open(lambda folder: store.Store(folder / "aml.db"))
    listed, closed, checked = {row["client"]: row for row in kept.work_list()}, kept.closed(), bool(kept.nightly_checks())
    found = []
    for client in records.load(main.RECORDS):
        if asked.get("client") and client["id"] != asked["client"]:
            continue
        client = records.after_decision(client, closed, {})
        due, row = checks.next_review(client), listed.get(client["id"])
        late = "Late" in row["reasons"] if row else False if checked else due is not None and due < checks.TODAY
        found.append({"client_id": client["id"], "last_rating": client["last_rating"], "last_review": client["last_review"] and client["last_review"].isoformat(), "next_review": due and due.isoformat(),
                      "late": "Yes" if late else "No", "on_work_list": "Yes" if row else "No" if checked else None, "reasons": ", ".join(row["reasons"]) or None if row else None,
                      "review_status": row["status"] if row else None, "who_decides": row["approver"] if row else None})
    return found


# The company assistant: an answer from the company documents that this person's team can open

def documents(copy, code, asked):
    from app import library, simple

    lib = copy.open(lambda folder: library.Library(folder))
    can_open, closed = lib.ready_for(asked["team"])
    answer = simple.ask(lib, asked["question"], can_open, closed)
    return {"text": answer.text, "sources": [{"document": source["name"], "section": source["section"]} for source in answer.sources]}


def serve(tool, code, data, address, model):
    out, sys.stdout = sys.stdout, sys.stderr  # so that nothing that the other tool prints gets between the answers
    sys.path[0] = str(code)
    if tool == "documents":
        from app import gemma, library
        library.OLLAMA, gemma.MODEL = address, model
    copy, answers = Copy(tool, data), {}  # {(state of the data, question, team): answer}
    for line in sys.stdin:
        asked = json.loads(line)
        try:
            copy.folder()
            key = json.dumps([copy.seen, asked], sort_keys=True)
            if tool != "documents" or key not in answers:
                answers = {} if tool != "documents" else answers
                answers[key] = {"complaints": complaints, "aml": aml, "documents": documents}[tool](copy, Path(code), asked)
            reply = {"found": answers[key]}
        except (urllib.error.URLError, ConnectionError) as error:
            reply = {"model_stopped": str(error)}
        except Exception as error:  # the CRM then answers from the rest, and names this source
            reply = {"problem": f"{type(error).__name__}: {error}"}
        out.write(json.dumps(reply) + "\n")
        out.flush()


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    serve(*sys.argv[1:])
