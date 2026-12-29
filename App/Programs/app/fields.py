"""The list of all fields that the CRM may store. It comes from fields.json, and nothing outside it can be kept."""
import json
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).parent.parent / "fields.json"
OUTSIDE = {"G", "H", "J", "N"}  # groups of section 5 that stay in another tool. The CRM may read them, and has no place for them
KINDS = {"text", "date", "number", "money", "choice"}


class UnknownField(Exception):
    pass


class UnknownGroup(Exception):
    """A field without a group of section 5: nobody could say who may see it."""


@dataclass(frozen=True)
class Field:
    key: str
    name: str
    words: tuple  # other words that staff use for it
    kind: str
    group: str  # the group that decides who sees it
    question: str  # the test question that only this field can answer
    choices: tuple = ()


@dataclass(frozen=True)
class Part:
    key: str
    name: str
    words: tuple
    fields: dict
    file: str = None  # of another tool: its SQLite file with a table of this key, when no code in others.py reads it
    outside: bool = False  # it stays in another tool


@dataclass(frozen=True)
class Fields:
    parts: dict
    paper_groups: dict
    ask_on_portal: dict  # {type of paper: "yes" or "no"}: may the client portal ask the client for it?
    others: dict  # what the Ask box reads in another tool. The CRM has no place to store it
    confirmed_by: list  # the ways to know that a client asked for a change. How a contact came is the field "how"

    def everything(self):
        """All lists that a question can be about: our own and those of the other tools."""
        return self.parts | self.others

    def check(self, part, names):
        """Stops when a detail is not in the list."""
        if part not in self.parts:
            raise UnknownField(f"There is no part '{part}' in fields.json")
        unknown = sorted(set(names) - set(self.parts[part].fields))
        if unknown:
            raise UnknownField(f"Not in fields.json: {part}, {', '.join(unknown)}")

    def paper_group(self, kind):
        """The group of a type of paper, and B for a note. A type that is not known gets F, so that fewer people can open it."""
        return next((group for group, kinds in self.paper_groups.items() if kind in kinds), "F")

    def group_of_name(self, name):
        """The group of the field with this plain name. When it is not known, or two fields share it, the strictest one counts."""
        groups = {f.group for part in self.parts.values() for f in part.fields.values() if f.name == name}
        return max(groups, default="F")

    def group_of_ai_row(self, row):
        """What the AI saved or suggested has the group of what it is about: a paper of group F, or a detail such as the source of wealth."""
        texts = " ".join(str(row.get(key) or "") for key in ("what_was_done", "about", "suggested", "changed_to"))
        if any(kind in texts for kind in self.paper_groups["F"] if kind != "Application form"):  # that a client filled in a form is no secret
            return "F"
        if not row.get("detail"):
            return "B"
        detail = next((name for name in self._names() if row["detail"].startswith(name)), "")  # "Date of birth of Edith Larkhill" has the group of a date of birth
        return "B" if detail in NOT_A_FIELD else self.group_of_name(detail)

    def _names(self):
        """The plain names, the longest first."""
        return sorted({f.name for part in self.parts.values() for f in part.fields.values()} | NOT_A_FIELD, key=len, reverse=True)


# Details in a suggestion of the AI that are not a field of the record, and tell nothing that Customer Services may not see
NOT_A_FIELD = {"Same person?", "Company", "Trust", "Address of the sender", "New phone number", "New email address", "Who may speak", "Director since", "Client ID", "Type of paper", "What is searched", "What is done"}


def load(file=FILE):
    listed = json.loads(Path(file).read_text(encoding="utf-8"))

    def read(kind):
        parts, known = {}, set(listed["groups"]) | (OUTSIDE if kind == "other_sources" else set())
        for part in listed[kind]:
            inside = {f["key"]: Field(**f | {"words": tuple(f["words"]), "choices": tuple(f.get("choices", ()))}) for f in part["fields"]}
            for one in inside.values():
                if one.group not in known:
                    raise UnknownGroup(f"The field {part['name']}, {one.name} has the group '{one.group}', which is not in the table of section 5 for this list")
            parts[part["key"]] = Part(part["key"], part["name"], tuple(part["words"]), inside, part.get("file"), kind == "other_sources")
        return parts
    return Fields(read("parts"), listed["paper_groups"], listed["ask_on_portal"], read("other_sources"), listed["confirmed_by"])
