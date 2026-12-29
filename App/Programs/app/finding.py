"""Finds the client of a paper with a fixed rule: the full name, and one more detail that agrees with our record."""
from dataclasses import dataclass, field

from app.second import is_in, pieces


@dataclass
class Found:
    client: str = None
    person: str = None
    agreed: list = field(default_factory=list)  # the details that agree, next to the name
    differences: list = field(default_factory=list)  # [(name of the detail, in our record, on the paper)]


def _same(a, b):
    return bool(a and b) and pieces(a) == pieces(b)


def find(details, people, text, database):
    """details: {key: value} of the paper. people: [{key: value}] of the persons in a list on the paper. text: all words of the paper."""
    clients = {row["client_id"]: row for row in database.rows("clients")}
    linked = database.rows("people")
    firm = details.get("company") or details.get("trust")
    if firm:
        fits = [(client, None) for client, row in clients.items() if _same(row["client_name"], firm)]
    else:
        fits = [(row["client_id"], row) for row in linked if _same(row["full_name"], details.get("full_name"))]
    results = [_compare(client, person, clients[client], [row for row in linked if row["client_id"] == client], details, people, text) for client, person in fits]
    if len(results) > 1:  # two clients with the same name: only the one with another detail that agrees
        results = [one for one in results if one.agreed]
    return results[0] if len(results) == 1 else Found()


def _compare(client_id, person, client, linked, details, people, text):
    found = Found(client_id, person["person_id"] if person else None)
    address = details.get("sender_address") or details.get("address")
    if is_in(client_id, text):
        found.agreed.append("Client ID")
    if person:
        for key, name in (("date_of_birth", "Date of birth"), ("nationality", "Nationality")):
            if details.get(key) and person[key]:
                if _same(details[key], person[key]):
                    found.agreed += [name] if key == "date_of_birth" else []
                else:
                    found.differences.append((name, person[key], details[key]))
        if address and person["address"]:
            if _same(address, person["address"]):
                found.agreed.append("Address")
            else:
                found.differences.append(("Address", person["address"], address))
    else:
        if address and any(_same(address, row["address"]) for row in linked):
            found.agreed.append("Address of a linked person")
        for one in people:
            if any(_same(one.get("full_name"), row["full_name"]) and _same(one.get("date_of_birth"), row["date_of_birth"]) for row in linked):
                found.agreed.append(f"{one['full_name']}, with the date of birth")
    for key, name in (("phone", "Phone number"), ("email", "Email address")):
        if client[key] and is_in(client[key], text):
            found.agreed.append(name)
    return found
