"""The one place that is asked before the AI saves or passes on anything alone: may this job work alone now?

Today it looks only at the switch of the team leader. Later it also reads the orders of the AI control centre, and nothing else has to change.
"""
PAPERS_AND_NOTES, PREPARED_CHANGES = "CRM-1", "CRM-2"  # the jobs, as the AI control centre names them
REASONS = ("The cause was put right and tested", "The check was wrong", "It was a test")


class ReasonNeeded(Exception):
    pass


class Gate:
    def __init__(self, database, log=None):
        self.database, self.log = database, log
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS switch_uses (id INTEGER PRIMARY KEY, used_on TEXT, used_by TEXT, turned TEXT, reason TEXT)")

    def may_work_alone(self, job):
        uses = self.uses()
        return not uses or uses[0]["turned"] == "on"

    def switch(self, on, account, now, reason=None):
        """Each use is saved with who and when. To switch it on, one of the three reasons is needed."""
        if on and reason not in REASONS:
            raise ReasonNeeded
        with self.database.change() as db:
            db.execute("INSERT INTO switch_uses (used_on, used_by, turned, reason) VALUES (?, ?, ?, ?)", (now, account["person"], "on" if on else "off", reason if on else None))
            if self.log:
                self.log.add(account, "Automatic saving switched", None, reason if on else "", now, db, "off" if on else "on", "on" if on else "off")

    def uses(self):
        """The newest first."""
        with self.database.change() as db:
            return [dict(row) for row in db.execute("SELECT * FROM switch_uses ORDER BY id DESC")]
