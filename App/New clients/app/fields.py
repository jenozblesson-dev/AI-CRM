"""The list of all fields that this tool may store. It comes from fields.json, and nothing outside it can be kept. The same code as in the CRM."""
import json
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).parent.parent / "fields.json"
KINDS = {"text", "date", "number", "money", "choice"}


class UnknownField(Exception):
    pass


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


@dataclass(frozen=True)
class Fields:
    parts: dict

    def check(self, part, names):
        """Stops when a detail is not in the list."""
        if part not in self.parts:
            raise UnknownField(f"There is no part '{part}' in fields.json")
        unknown = sorted(set(names) - set(self.parts[part].fields))
        if unknown:
            raise UnknownField(f"Not in fields.json: {part}, {', '.join(unknown)}")


def load(file=FILE):
    listed = json.loads(Path(file).read_text(encoding="utf-8"))
    parts = {}
    for part in listed["parts"]:
        inside = {f["key"]: Field(**f | {"words": tuple(f["words"]), "choices": tuple(f.get("choices", ()))}) for f in part["fields"]}
        parts[part["key"]] = Part(part["key"], part["name"], tuple(part["words"]), inside)
    return Fields(parts)
