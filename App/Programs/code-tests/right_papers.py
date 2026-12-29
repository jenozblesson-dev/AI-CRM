"""The right details of each practice paper, given back in the form that the app asks for. Only the tests use it.

It stands in for the AI model. What the second reading tool reads, the comparison and the client are real.
"""
import json
import re

import openpyxl
from helpers import PROJECT

BOOK = PROJECT / "tests" / "practice-answers.xlsx"
MET = {"In person": "I met a Fernhaven adviser in person", "Remote": "I applied by post or online"}


def rows(sheet):
    book = openpyxl.load_workbook(BOOK, read_only=True, data_only=True)
    headings, *found = book[sheet].iter_rows(values_only=True)
    book.close()
    return [dict(zip(headings, row)) for row in found]


class RightReader:
    """A pretend model that reads the paper perfectly. changes: {field: another value}, to let it make a mistake."""
    def __init__(self, paper, own=None, **changes):
        """own: one of our own examples, in the place of a practice paper."""
        self.kind = own["Type of paper"] if own else next(row["Type of paper"] for row in rows("Papers") if row["No."] == paper)
        self.by_hand = "by hand" in (own or next(row for row in rows("Papers") if row["No."] == paper))["How it looks"]
        self.whole, self.people, self.sent = {}, {}, []
        for row in [{"Paper": paper, "Person": who, "Detail": key, "Right value": value} for who, key, value in own["Details"]] if own else rows("Paper details"):
            if row["Paper"] == paper:
                (self.people.setdefault(row["Person"], {}) if row["Person"] else self.whole)[row["Detail"]] = str(row["Right value"])
        self.changes = changes

    def __call__(self, body):
        self.sent.append(body)
        asked = body["format"]["properties"]
        if "cross" in asked:  # one box to tick by itself
            option, right = re.search(r'with the words "(.+?)" behind it', body["messages"][0]["content"])[1], self.whole | self.changes
            crossed = {right.get("client_type"), right.get("product"), right.get("prefers"), MET.get(right.get("how_met"), right.get("how_met")), "We are a regulated financial firm" if right.get("regulated") == "Yes" else None}
            return {"message": {"content": json.dumps({"cross": option in crossed})}}
        return {"message": {"content": json.dumps({key: self._people(shape) if key == "people" else self._one(key, shape) for key, shape in asked.items()})}}

    def _one(self, key, shape):
        if key in self.changes:
            return self.changes[key]
        if key == "type":
            return self.kind
        if key == "by_hand":
            return self.by_hand
        letter = self.kind in ("Letter", "Change of details")
        old = self.whole.get("old_address")
        names = {"company": self.whole.get("company") or (self.whole.get("client_name") if self.whole.get("client_type") in ("Company", "Trust") else None),
                 "company_country": self.whole.get("country") if self.whole.get("client_type") in ("Company", "Trust") else None,
                 "sender_address": old or self.whole.get("address"), "new_address": self.whole.get("address") if old else None,
                 "new_phone": self.whole.get("phone") if letter else None, "how_met": MET.get(self.whole.get("how_met")),
                 "main_contact": self.whole.get("main_contact") if self.whole.get("client_type") != "Individual" else None,
                 "regulated": "We are a regulated financial firm" if self.whole.get("regulated") == "Yes" else None}  # an empty box means No
        value = names[key] if key in names else self.whole.get(key)
        return value or ("No box has a cross" if "enum" in shape else None)

    def _people(self, shape):
        fields = shape["items"]["properties"]
        return [{key: name if key == "full_name" else self.changes.get(key, details.get(key)) for key in fields} for name, details in self.people.items()]
