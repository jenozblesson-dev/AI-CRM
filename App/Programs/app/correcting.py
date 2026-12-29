"""A person corrects "How I read your question", and ordinary code searches again. The AI model is not asked."""
import re
from html import escape

from app import computed, search
from app.second import as_date

NEW = "new"  # the empty line for one more condition
NOTHING = ("is empty", "is not empty")


class NotPossible(Exception):
    """A list or field that this person may not see, or that does not exist."""


def fields_for(records, access, part):
    """The names of the fields of a list that this person may pick from."""
    found = search.names(records.fields, part)
    may_see = {of: {*records.visible(of or part.key, access), *(() if of else computed.FIELDS.get(part.key, {}))} for of in {of for _, of in found.values()}}
    return [name for name, (field, of) in found.items() if field.key in may_see[of]]


def lists_for(records, access):
    return [part for part in records.fields.everything().values() if records.visible(part.key, access)]


def _select(name, options, chosen):
    listed = options if chosen in options else [chosen, *options]
    return f'<select name="{name}">' + "".join(f'<option{" selected" if one == chosen else ""}>{escape(one)}</option>' for one in listed) + "</select>"


def form(number, read, records, access, client_name, searched=True, opened=False):
    """One line for each part of the reading. client_name: the client that the search keeps to, or nothing. searched: False when the person did not press "Search" yet. opened: the boxes are open from the start."""
    part = next(one for one in records.fields.everything().values() if one.name == read["part"])
    names, raw = fields_for(records, access, part), read["raw"]
    lines = f'<p><label>What is searched {_select("part", [one.name for one in lists_for(records, access)], read["part"])}</label></p>\n'
    if client_name:
        lines += f'<p><label class="choice"><input type="checkbox" name="only_client" value="yes" checked> Only {escape(client_name)}</label></p>\n'
    for n, one in [*enumerate(raw["filters"]), (NEW, {"field": "", "test": "is", "value": ""})]:
        joined = f'<input type="hidden" name="or|{n}" value="yes">or ' if one.get("or") else ""
        lines += (f'<p class="condition">{joined}<label>{"One more condition" if n == NEW else "Condition"} {_select(f"field|{n}", ["", *names] if n == NEW else names, one["field"])}</label> <label>{_select(f"test|{n}", search.TESTS, one["test"])}<span class="skip">Comparison</span></label> '
                  f'<label><input name="value|{n}" value="{escape(str(one["value"] or ""))}" size="18"><span class="skip">Value</span></label>'
                  + ("" if n == NEW else f' <label class="choice"><input type="checkbox" name="remove|{n}" value="yes"> Remove</label>') + "</p>\n")
    lines += f'<p><label>What is done {_select("do", search.ACTIONS, raw["do"])}</label> <label>With which field {_select("of", ["", *names], raw["of"])}</label></p>\n'
    if searched:
        return f"""<details><summary>Correct this reading</summary><form method="post" action="/answers/{number}/correct" class="reading">{lines}<p><button>Search again</button></p></form></details>
"""
    button = "<p><button>Search</button></p>"
    inside = f"<h3>Build the search</h3>\n{lines}{button}" if opened else f"{button}\n<details><summary>Correct this reading</summary>{lines}</details>"
    return f"""<form method="post" action="/answers/{number}/search" class="reading">{inside}</form>
"""


def corrected(read, sent, records, access):
    """What the person made of the reading. sent: the boxes of the form. BadPlan says why a value does not fit."""
    part = next((one for one in lists_for(records, access) if one.name == sent.get("part")), None)
    if not part:
        raise NotPossible
    names, filters = fields_for(records, access, part), []
    same_list = part.name == read["part"]
    for n in [*range(len(read["raw"]["filters"])), NEW]:
        field = sent.get(f"field|{n}", "")
        if not field or sent.get(f"remove|{n}") == "yes" or not same_list and field not in names and n != NEW:  # a condition of the old list does not fit the new one
            continue
        if field not in names:
            raise NotPossible
        test = sent.get(f"test|{n}", "is")
        filters.append({"field": field, "test": test, "value": "" if test in NOTHING else _date_or_words(sent.get(f"value|{n}", ""))} | ({"or": True} if sent.get(f"or|{n}") == "yes" and filters else {}))
    of = sent.get("of", "")
    if of and of not in names and same_list:
        raise NotPossible
    do = sent.get("do", "List")
    raw = {"filters": filters, "do": do, "of": "" if do in ("List", "Count") or of not in names else of, "show": [one for one in read["raw"]["show"] if one in names], "corrected": [], "client": ""}
    if do not in ("List", "Count") and not raw["of"]:
        raise search.BadPlan(f"Choose the field for {do}.")
    search.read(part.name, raw, records.fields)
    keeps_client = bool(read["client"]) and sent.get("only_client") == "yes"
    return read | {"source": "records", "part": part.name, "raw": raw, "client": read["client"] if keeps_client else None, "person": read["person"] if keeps_client else None, "by_person": True}


def _date_or_words(text):
    """ "5 January 2027" and "January 2027" become the way a plan writes a date. Everything else stays."""
    text = " ".join(text.split())
    if found := re.fullmatch(r"([A-Za-z]+) (\d{4})", text):
        month = next((n for n, name in enumerate(search.MONTHS, 1) if name.lower() == found[1].lower()), None)
        return f"{found[2]}-{month:02}" if month else text
    return (as_date(text) or text) if re.search(r"[A-Za-z/]", text) else text


def _words(one):
    return f"{'or ' if one.get('or') else ''}{one['field']} {one['test']} {one['value']}".strip()


def differences(before, after):
    """[(the detail, the part before, the part after)], one for each part that the person changed."""
    found = [("What is searched", before["part"], after["part"])] if before["part"] != after["part"] else []
    if before["client"] and not after["client"]:
        found.append(("Client ID", before["client"], "Removed"))
    old, new = [[_words(one) for one in read["raw"]["filters"]] for read in (before, after)]
    gone, came = [one for one in old if one not in new], [one for one in new if one not in old]
    name = {_words(one): one["field"].removeprefix(search.OF_CLIENT) for read in (before, after) for one in read["raw"]["filters"]}
    for one in list(gone):
        partner = next((other for other in came if name[other] == name[one]), came[0] if len(gone) == len(came) else None)
        if partner:
            came.remove(partner)
        found.append((name[one], one, partner or "Removed"))
        gone.remove(one)
    found += [(name[one], "No condition", one) for one in came]
    done = [f"{read['raw']['do']} {read['raw']['of']}".strip() for read in (before, after)]
    return found + ([("What is done", *done)] if done[0] != done[1] else [])
