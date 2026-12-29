"""Two records that may belong to one person. A person says "same" or "different", with a reason, and no record is ever joined."""
from rapidfuzz import fuzz

from app.contacts import AlreadyDone
from app.gate import PAPERS_AND_NOTES
from app.texts import say

ALIKE = 85  # out of 100, for a name with the same date of birth
SAME, DIFFERENT = "same", "different"


def alike(name, other):
    return fuzz.token_set_ratio(name.lower(), other.lower()) >= ALIKE


class Pairs:
    def __init__(self, database, log):
        self.database, self.log = database, log
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS pairs (first TEXT, second TEXT, decision TEXT, reason TEXT, decided_by TEXT, decided_on TEXT, PRIMARY KEY (first, second))")

    def decided(self):
        """{(client, client): the decision}"""
        with self.database.change() as db:
            return {(row["first"], row["second"]): dict(row) for row in db.execute("SELECT * FROM pairs")}

    def alike(self):
        """{(client, client): (name, name)} for every two clients with a linked person who has the same date of birth and a similar name."""
        by_birth, found = {}, {}
        for row in self.database.rows("people"):
            if row["date_of_birth"] and row["full_name"]:
                by_birth.setdefault(row["date_of_birth"], []).append(row)
        for rows in by_birth.values():
            for n, one in enumerate(rows):
                for other in rows[n + 1:]:
                    if one["client_id"] != other["client_id"] and alike(one["full_name"], other["full_name"]):
                        first, second = sorted((one, other), key=lambda row: row["client_id"])
                        found[first["client_id"], second["client_id"]] = first["full_name"], second["full_name"]
        return found

    def open(self):
        done = self.decided()
        return {pair: names for pair, names in self.alike().items() if pair not in done}

    def of(self, client):
        """(what waits, what is the same): two lists of (the other client, its name, the decision or nothing)"""
        done, waits, same = self.decided(), [], []
        for pair, names in self.alike().items():
            if client not in pair:
                continue
            place = 1 - pair.index(client)
            decision = done.get(pair)
            if not decision:
                waits.append((pair[place], names[place], None))
            elif decision["decision"] == SAME:
                same.append((pair[place], names[place], decision))
        return waits, same

    def note(self, db, client, other, decision, reason, account, now):
        """Inside a running save. A later decision replaces an earlier one, and both stand in the record."""
        first, second = sorted((client, other))
        db.execute("INSERT OR REPLACE INTO pairs VALUES (?, ?, ?, ?, ?, ?)", (first, second, decision, reason, account["person"], now))
        self.log.add(account, "Said that two records are of the same person" if decision == SAME else "Said that two records are of different persons", client, f"{first} and {second}. {reason}", now, db)

    def decide(self, client, other, decision, reason, account, seconds, now, add_suggestions):
        pair = tuple(sorted((client, other)))
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT decision FROM pairs WHERE first = ? AND second = ?", pair).fetchone()
            if before and before[0] == decision:
                raise AlreadyDone
            self.note(db, client, other, decision, reason, account, now)
            if not before:  # only the first decision answers the suggestion of the app
                add_suggestions(db, client, f"The records {pair[0]} and {pair[1]}", [("Same person?", say("same_person", who=other), "", "Taken" if decision == SAME else "Not used", None)], account, seconds, job=PAPERS_AND_NOTES)
