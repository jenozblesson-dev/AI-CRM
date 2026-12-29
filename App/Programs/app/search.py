"""Search plans: what the AI model may ask for, and the ordinary code that checks it, searches, counts and adds up.

The model never writes a database command. It fills in a plan with names from fields.json, and a plan that does not fit is refused.
"""
import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from app import computed
from app.pages import NOT_RECORDED, day
from app.possible import CLOSED, NOT_OPEN_YET, NotShown
from app.records import Hidden
from app.rules import source
from app.texts import say

TESTS = ["is", "is not", "contains", "before", "after", "at least", "at most", "more than", "less than", "is empty", "is not empty"]
ACTIONS = ["List", "Count", "Add up", "Average", "Highest", "Lowest"]
NOT_LISTED = "Something that is not in this list"
TIMES = ("working_days", "days_allowed", "late")  # they are only clear together
OF_CLIENT = "Client: "  # before the name of a client's field, when the question is about another part
NUMBERS, DATES = {"number", "money"}, {"date"}
PLURAL = {"Linked person": "Linked people", "Address change": "Address changes", "Saved by the AI": "Saved by the AI", "Permission to speak": "Permissions to speak"}
PAGE = 20  # rows on one page, and the most rows that the model gets to read
MONTHS = "January February March April May June July August September October November December".split()


class BadPlan(Exception):
    """The plan does not fit. The words say why, so that the model can correct it."""


@dataclass
class Filter:
    name: str
    field: object
    of: str  # the key of the other list that the field is in, such as the client or a complaint. Empty for a field of the list itself
    test: str
    value: object
    either: bool = False  # this condition or the one before it


@dataclass
class Plan:
    part: object
    filters: list = field(default_factory=list)
    show: list = field(default_factory=list)  # [(name, field, of)]
    do: str = "List"
    of: tuple = None
    not_listed: bool = False


@dataclass
class Result:
    part: object
    rows: list
    columns: list  # [(key in the row, name, kind)]
    reading: str
    notes: str
    number: object = None
    own_id: str = ""
    do: str = "List"
    of: object = None  # the field that was added up or compared
    nothing_recorded: list = field(default_factory=list)  # the names of the fields that were asked for, when all of them are empty in every row
    beside: str = ""  # a line for the person beside a count, which the AI model does not get


def plural(name):
    return PLURAL.get(name, name + "s")


def names(fields, part):
    """{plain name: (field, the other list that it is in)} for everything that a question about this part can use. The records of another list belong together through the client."""
    found = {f.name: (f, "") for f in [*part.fields.values(), *computed.FIELDS.get(part.key, {}).values()]}
    if "client_id" not in part.fields:
        return found
    if part.key != "clients":
        found |= {OF_CLIENT + f.name: (f, "clients") for f in fields.parts["clients"].fields.values() if f.key != "client_id"}
    for other in fields.others.values():
        if other.key != part.key and "client_id" in other.fields:
            found |= {f"{other.name}: {f.name}": (f, other.key) for f in other.fields.values() if f.key != "client_id"}
    return found


def read(part_name, raw, fields):
    """Checks the plan that the model filled in, and turns each value into a real date, number or choice."""
    part = next((p for p in fields.everything().values() if p.name == part_name), None)
    if not part:
        raise BadPlan(f"There is no part called {part_name}.")
    known = names(fields, part)

    def look_up(name):
        if name not in known:
            raise BadPlan(f"There is no field called {name} in this part.")
        return known[name]

    filters = []
    not_listed = NOT_LISTED in [raw["of"], *raw["show"], *(item["field"] for item in raw["filters"])]
    if not_listed:
        return Plan(part, not_listed=True)
    for item in raw["filters"]:
        found, of = look_up(item["field"])
        if item["test"] not in TESTS:
            raise BadPlan(f"There is no test called {item['test']}.")
        value = None if item["test"].endswith("empty") else _value(found, item["test"], str(item["value"]).strip())
        filters.append(Filter(item["field"], found, of, item["test"], value, bool(filters) and bool(item.get("or"))))
    if raw["do"] not in ACTIONS:
        raise BadPlan(f"There is no action called {raw['do']}.")
    of = None
    if raw["do"] not in ("List", "Count"):
        found, other = look_up(raw["of"])
        if found.kind not in NUMBERS and not (found.kind in DATES and raw["do"] in ("Highest", "Lowest")):
            if found.group != "F":  # a hidden field is refused as hidden, whatever its kind
                raise BadPlan(f"{raw['of']} is not a number, so {raw['do']} is not possible.")
        of = (raw["of"], found, other)
    show = [(name, *look_up(name)) for name in dict.fromkeys(raw["show"])]
    return Plan(part, filters, show, raw["do"], of)


def _value(found, test, text):
    if not text:
        raise BadPlan(f"The test on {found.name} has no value. Use the test 'is empty' to find what is not filled in.")
    if found.kind in DATES:
        if not re.fullmatch(r"\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?", text):
            raise BadPlan(f"{text} is not a date. Write a day as 2026-05-31, a month as 2026-05, or a year as 2026.")
        return text
    if found.kind in NUMBERS:
        plain = re.sub(r"[,£%\s]|pounds|seconds|days", "", text)
        if not re.fullmatch(r"-?\d+(\.\d+)?", plain):
            raise BadPlan(f"{text} is not a number.")
        return float(plain)
    if found.choices and test in ("is", "is not"):
        best = process.extractOne(text, found.choices, scorer=fuzz.ratio, processor=str.lower, score_cutoff=80)
        if not best:
            raise BadPlan(f"{text} is not possible for {found.name}. Choose one of: {', '.join(found.choices)}.")
        return best[0]
    return text


def allowed(plan, records, access):
    """Hidden when the plan uses a field that this person may not see. Gives (each field with its list, each list)."""
    used = [(f.field, f.of) for f in plan.filters] + [(f, of) for _, f, of in plan.show] + ([plan.of[1:]] if plan.of else [])
    lists = {"": plan.part.key} | {of: of for _, of in used if of}
    may_see = {of: {*records.visible(part, access), *(() if of else computed.FIELDS.get(part, {}))} for of, part in lists.items()}
    if any(f.key not in may_see[of] for f, of in used):
        raise Hidden(plan.part.key)
    return used, lists


def reading(plan, records, access, client_id=None):
    """How the question was read, without a search."""
    known = client_id and "client_id" in plan.part.fields and records.visible("clients", access)
    return _reading(plan, next(iter(records.find("clients", access, client_id=client_id)), None) if known else None)


def run(plan, records, access, client_id=None):
    """Searches with the access of this person. A field that they may not see stops the search before anything is read."""
    used, lists = allowed(plan, records, access)
    of_clients = "client_id" in plan.part.fields
    where = {"client_id": client_id} if client_id and of_clients else {}
    rows = [computed.add(plan.part.key, row) for row in records.find(plan.part.key, access, **where)]
    beside = {}  # {other list: {client: its records}}
    for of in {of for of in lists if of} | ({"clients"} if of_clients and records.visible("clients", access) else set()):
        for row in rows if of == plan.part.key else records.find(of, access, **where):
            beside.setdefault(of, {}).setdefault(row["client_id"], []).append(row)

    def cells(row, key, of):
        """The value of a field for this row: one, or in another list one for each record of the same client."""
        return [other[key] for other in beside.get(of, {}).get(row["client_id"], [])] if of else [row[key]]

    def cell(row, key, of):
        """One value for a table or a total."""
        there = [value for value in cells(row, key, of) if value is not None]
        return None if not there else there[0] if len(set(there)) == 1 else ", ".join(map(str, dict.fromkeys(there)))

    def fits_one(row, one):
        found = cells(row, one.field.key, one.of)
        if one.test in ("is empty", "is not"):  # true for each of them, and not only for one
            return all(_fits(value, one.test, one.value, one.field.kind) for value in found) and (bool(found) or one.test == "is empty")
        return any(_fits(value, one.test, one.value, one.field.kind) for value in found)

    timed_facts = {f.key for f, of in used if not of} & {*TIMES}
    notes, before = [*dict.fromkeys(row[computed.NOT_KNOWN] for row in rows if computed.NOT_KNOWN in row)] if timed_facts else [], rows
    for one in plan.filters:
        found_so_far = rows
        if one.either:
            rows = before
        before = rows
        if not one.test.endswith("empty"):
            empty = sum(cell(row, one.field.key, one.of) is None for row in rows)
            if empty and one.test != "is" and one.test != "contains":
                notes.append(_not_recorded(empty, one.field.name))
        fits = [row for row in rows if fits_one(row, one)]
        if not fits and one.test == "contains" and " " in str(one.value):
            fits = [row for row in rows if any(_every_word(one.value, value) for value in cells(row, one.field.key, one.of))]
            if fits:
                notes.append(f"Nothing has exactly the words {one.value}, so each word was searched by itself.")
        rows = [row for row in before if row in found_so_far or row in fits] if one.either else fits
    number = len(rows) if plan.do == "Count" else None
    if plan.of:
        name, found, of = plan.of
        with_value = [row for row in rows if not isinstance(cell(row, found.key, of), (NotShown, type(None)))]
        if (empty := sum(cell(row, found.key, of) is None for row in rows)) and plan.do in ("Add up", "Average"):
            notes.append(_not_recorded(empty, found.name))
        rows, number = _work_out(plan.do, with_value, lambda row: cell(row, found.key, of))
    columns = _columns(plan, records.visible("clients", access), rows, records.visible(plan.part.key, access))
    for row in rows:
        for key, _, _, of in columns:
            if of:
                row[key] = cell(row, key.removeprefix(f"{of}."), of)
    return Result(plan.part, rows, [column[:3] for column in columns], _reading(plan, next(iter(beside.get("clients", {}).get(client_id, [])), None)), " ".join(notes),
                  number, columns[0][0], plan.do, plan.of and plan.of[1],
                  [f.name for _, f, _ in plan.show] if rows and plan.show and all(cell(row, f.key, of) is None for row in rows for _, f, of in plan.show) else [],
                  _possible(rows) if plan.do == "Count" and plan.part.key == "clients" else "")


def _possible(rows):
    """How many of the counted clients have no open account."""
    count = {status: sum(row.get("status") == status for row in rows) for status in (NOT_OPEN_YET, CLOSED)}
    return " ".join(say(words, count=count[status]) for status, words in ((NOT_OPEN_YET, "possible_counted"), (CLOSED, "closed_counted")) if count[status])


def unknown_value(plan, records, access):
    """A sentence when the plan looks for a value that no record has in this field. Only for fields that this person may see."""
    for one in plan.filters:
        part = one.of or plan.part.key
        if part in records.fields.others:
            continue  # reading another tool only for a hint is not worth the time
        if one.test == "is" and one.field.kind == "text" and one.field.key in records.visible(part, access):
            if str(one.value).lower() not in {str(value).lower() for value in records.held(part, access, one.field.key)}:
                return f"No record has {one.value} under {one.field.name}."
    return None


def _not_recorded(count, name):
    return f"For {count} more, nothing is recorded under {name}."


def _fits(cell, test, value, kind):
    if isinstance(cell, NotShown):  # nothing can be learned about it, also not with "is empty"
        return False
    if test == "is empty":
        return cell is None
    if cell is None:
        return False
    if test == "is not empty":
        return True
    if kind in DATES:
        cell = cell[:len(value)]  # a month or a year is compared as a whole
    elif kind in NUMBERS:
        cell = float(cell)
    else:
        cell, value = str(cell).lower(), str(value).lower()
    if test == "contains":
        return cell == value if kind in NUMBERS else value in cell
    return {"is": cell == value, "is not": cell != value, "before": cell < value, "less than": cell < value, "after": cell > value, "more than": cell > value,
            "at least": cell >= value, "at most": cell <= value}[test]


def _every_word(value, cell):
    return cell is not None and all(word in str(cell).lower() for word in value.lower().split())


def _work_out(do, rows, cell):
    if not rows:
        return rows, None
    values = [cell(row) for row in rows]
    if do == "Add up":
        return rows, sum(values)
    if do == "Average":
        return rows, round(sum(values) / len(values), 1)
    best = max(values) if do == "Highest" else min(values)
    return [row for row, value in zip(rows, values) if value == best], best


def timed(part):
    """If this list has a time allowed by a rule of ours. "Late?" of an AML review is another field."""
    return "late" in computed.FIELDS.get(part.key, {})


def _columns(plan, visible, rows, own_visible):
    """What the table shows: the record's own number, the client, and each field that the question uses. When no special field is
    asked for, it also shows every field of the part that is filled in somewhere."""
    own, *others = [field for field in plan.part.fields.values() if field.key in own_visible]
    columns = [(own.key, own.name, own.kind, "")]
    if plan.part.key != "clients" and "client_name" in visible and "client_id" in plan.part.fields:
        columns.append(("clients.client_name", "Client", "text", "clients"))
    asked = [(f, of) for _, f, of in plan.show] + [(f.field, f.of) for f in plan.filters] + ([plan.of[1:]] if plan.of else [])
    if not plan.show:
        asked += [(f, "") for f in others if f.key != "client_id" and any(row.get(f.key) is not None for row in rows) and (plan.part.key != "clients" or f.key in ("client_name", "client_type", "product", "status"))]
    if timed(plan.part) and any(f.key in TIMES for f, _ in asked):
        asked += [(computed.FIELDS[plan.part.key][key], "") for key in TIMES]
    for found, of in asked:
        key = f"{of}.{found.key}" if of else found.key
        if key not in [column[0] for column in columns] and (of or plan.part.key != "clients" or found.key in visible):
            columns.append((key, found.name, found.kind, of))
    if plan.part.key == "clients" and "client_name" not in [column[0] for column in columns]:
        columns.insert(1, ("client_name", "Client name", "text", ""))
    return columns


def _when(text):
    if len(text) == 4:
        return text
    return f"{MONTHS[int(text[5:7]) - 1]} {text[:4]}" if len(text) == 7 else day(text)


def _reading(plan, client):
    """One line that says how the question was read, so that a wrong reading is easy to see."""
    lines = [plural(plan.part.name)]
    if client:
        lines[0] += f" of {client['client_name']} ({client['client_id']})"
    for one in plan.filters:
        value = "" if one.value is None else _when(one.value) if one.field.kind in DATES else f"{one.value:,g}" if one.field.kind in NUMBERS else one.value
        test = {"is empty": f"is \"{NOT_RECORDED}\"", "is not empty": "is recorded"}.get(one.test, one.test)
        name = one.name.replace(OF_CLIENT, "").rstrip("?")
        if one.either:
            same = last.name == one.name and last.test == one.test
            lines[-1] += f" or {value}" if same else f", or {name} {test} {value}".rstrip()
        else:
            lines.append(f"{name} {test} {value}".strip())
        last = one
    if plan.do != "List":
        lines.append({"Count": "Counted", "Add up": "Added up", "Average": "The average", "Highest": "The highest", "Lowest": "The lowest"}[plan.do]
                     + (f": {plan.of[0].replace(OF_CLIENT, '')}" if plan.of else ""))
    text = ". ".join(lines) + "."
    keys = {f.field.key for f in plan.filters} | {f.key for _, f, _ in plan.show} | ({plan.of[1].key} if plan.of else set())
    if timed(plan.part) and keys & set(TIMES):
        text += f" {say('time_allowed', source=source('days_transfer'))}" + (f" {say('holds_left_out')}" if plan.part.key == "withdrawals" else "")
    return text
