"""Who looks after a client in Customer Services, and the one entry of a client that is pinned to the top of the page.

A possible client has nobody: the adviser is chosen when the account opens.
"""
from app.possible import OPEN

ADVISERS = ("Customer Services adviser", "New joiner in Customer Services")  # the first one gets the first client


def advisers(staff_list):
    """The names of the people who can look after clients. staff_list: rows of sign-in name, name, job and team."""
    return [row[1] for job in ADVISERS for row in staff_list if row[2] == job]


class Owners:
    def __init__(self, database, log, staff_list):
        self.database, self.log, self.staff_list = database, log, staff_list
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS pins (client_id TEXT PRIMARY KEY, contact_id TEXT)")
            db.execute("BEGIN IMMEDIATE")
            has = self._has(db)
            for client, status in db.execute("SELECT client_id, status FROM clients WHERE looked_after_by IS NULL AND _hidden IS NULL ORDER BY row").fetchall():
                name = self._fewest(has)
                has[name] = has.get(name, 0) + 1  # also for a possible client, who gets nobody, so that everyone else keeps the same adviser as before
                if status == OPEN:
                    db.execute("UPDATE clients SET looked_after_by = ? WHERE client_id = ?", (name, client))

    def advisers(self):
        return advisers(self.staff_list)

    def next(self, db):
        """The adviser with the fewest clients, inside a running save."""
        return self._fewest(self._has(db))

    @staticmethod
    def _has(db):
        return dict(db.execute("SELECT looked_after_by, COUNT(*) FROM clients WHERE _hidden IS NULL AND looked_after_by IS NOT NULL GROUP BY looked_after_by").fetchall())

    def _fewest(self, has):
        return min(self.advisers(), key=lambda name: has.get(name, 0), default=None)

    def give(self, client, name, account, now):
        """The caller has checked that this person may do it, and that the name is one of advisers()."""
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            before = db.execute("SELECT looked_after_by FROM clients WHERE client_id = ?", (client,)).fetchone()[0]
            if before == name:
                return
            db.execute("UPDATE clients SET looked_after_by = ? WHERE client_id = ?", (name, client))
            self.log.add(account, "Client given to an adviser", client, self.database.fields.parts["clients"].fields["looked_after_by"].name, now, db, before, name)

    # The pinned entry. It has a table of its own, because it is about the page and not about the client

    def pinned(self, client):
        with self.database.change() as db:
            row = db.execute("SELECT contact_id FROM pins WHERE client_id = ?", (client,)).fetchone()
        return row[0] if row else None

    def pin(self, client, contact, account, now):
        """contact: the number of an entry of this client. Nothing takes the pin off."""
        with self.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM pins WHERE client_id = ?", (client,))
            if contact:
                db.execute("INSERT INTO pins VALUES (?, ?)", (client, contact))
            self.log.add(account, "Pinned an entry" if contact else "Took the pin off", client, contact or "", now, db)
