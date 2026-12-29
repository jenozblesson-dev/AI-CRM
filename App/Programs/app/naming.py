"""Finds which client a person means, from a name as people type it: "colin strathdees", "the Zielonys" or "Grace"."""
import re

from rapidfuzz import fuzz

ALIKE = 85  # out of 100. "strathdees" and "strathdee" have 95, "John" and "Joan" 75
TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "sir", "lady"}
NO_NAME = TITLES | set("""a all an and any as at by each every everybody everyone for from in is it none of on or our ours the their them they to us we who whom with you your me my i
account accounts business businesses caller callers client clients colleague companies company couple customer customers family firm firms individual individuals investor investors
joint limited ltd member members nobody people person persons staff team trust trustee trustees trusts new old""".split())


def _words(text):
    return [re.sub(r"['’]s?$", "", word) for word in re.findall(r"[^\W_][\w'’-]*", text.lower())]


class Naming:
    def __init__(self, records, staff_names=()):
        self.records = records
        self.staff = [set(_words(name)) for name in staff_names]

    def _listed(self):
        """[(client ID, person ID or nothing, the words of the name)], and the words of all countries."""
        clients, people = self.records._all("clients"), self.records._all("people")
        listed = [(row["client_id"], None, set(_words(row["client_name"]))) for row in clients]
        linked = [(row["client_id"], row["person_id"], set(_words(row["full_name"]))) for row in people]
        main_contacts = [(row["client_id"], None, set(_words(row["main_contact"]))) for row in clients if row["main_contact"]]
        listed += linked + [one for one in main_contacts if (one[0], one[2]) not in [(client, name) for client, _, name in linked]]
        places = set(_words(" ".join(filter(None, [row["country"] for row in clients + people] + [row["nationality"] for row in people]))))
        return listed, places

    def words(self):
        """Every word that is part of a client's or linked person's name."""
        return {word for _, _, words in self._listed()[0] for word in words} - NO_NAME

    def find(self, text):
        """[(client ID, person ID or nothing)] of everyone who fits, or None when the text holds no name of a client."""
        listed, places = self._listed()
        codes = [code.upper() for code in re.findall(r"\bfw\d+(?:-\d+)?\b", text.lower())]
        if codes:
            return [(client, person) for client, person, _ in listed if client == codes[0].split("-")[0] and person == (codes[0] if "-" in codes[0] else None)]
        words = [word for word in _words(text) if word not in NO_NAME]
        if not words or set(words) <= places or any(set(words) <= name for name in self.staff):
            return None
        for same in (lambda a, b: a == b, lambda a, b: fuzz.ratio(a, b) >= ALIKE):
            fits = [(client, person) for client, person, name in listed if all(any(same(word, part) for part in name) for word in words)]
            if fits:
                return self._one_for_each(fits)
        return []

    def is_client(self, text, client_id):
        """True when the text is only the name of this client, and not of one of its other linked people."""
        name = next(words for client, person, words in self._listed()[0] if client == client_id and not person)
        words = [word for word in _words(text) if word not in NO_NAME]
        return bool(words) and all(any(fuzz.ratio(word, part) >= ALIKE for part in name) for word in words)

    def _one_for_each(self, fits):
        """The client itself when its own name fits, or when more than one linked person fits."""
        persons = {}
        for client, person in fits:
            persons.setdefault(client, []).append(person)
        return [(client, found[0] if len(found) == 1 else None) for client, found in persons.items()]
