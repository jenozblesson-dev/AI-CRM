"""What is new for a person since they last looked: tasks that somebody else, or a file from another tool, gave them.

Contacts writes a line when a task gets an owner. A line is only a pointer: the words are read again from the task, so it never shows what the person may no longer see.
"""
from html import escape

from app.contacts import OPEN
from app.note_page import due_day
from app.pages import day

SHOWN = 30


class News:
    def __init__(self, database, contacts):
        self.database, self.contacts = database, contacts
        with database.change() as db:
            db.execute("CREATE TABLE IF NOT EXISTS news_seen (who TEXT PRIMARY KEY, last INTEGER)")

    def lines(self, account):
        """The newest first: [{"id", "day", "given_by", "task", "new"}]. Only open tasks that still belong to this person or their team. What they gave themselves is no news."""
        with self.database.change() as db:
            seen = (db.execute("SELECT last FROM news_seen WHERE who = ?", (account["name"],)).fetchone() or [0])[0]
            rows = [dict(row) for row in db.execute("SELECT * FROM news ORDER BY id DESC")]
        tasks, found = {row["task_id"]: row for row in self.database.rows("tasks") if row["status"] == OPEN and self.contacts.owns(row, account)}, {}
        for row in rows:
            task = tasks.get(row["task_id"])
            if task and row["owner"] == task["owner"] and row["given_by"] != account["person"]:
                found.setdefault(row["task_id"], row | {"task": task, "new": row["id"] > seen})
        return list(found.values())[:SHOWN]

    def looked(self, account):
        with self.database.change() as db:
            db.execute("INSERT OR REPLACE INTO news_seen SELECT ?, COALESCE(MAX(id), 0) FROM news", (account["name"],))


def link(count, here):
    """In the header of every page, so that the number also shows on a phone, where the menu is closed."""
    return f'<a class="news" href="/news"{" aria-current=page" if here else ""}>News{f"<span class=\"count\">{count}<span class=\"unseen\"> new</span></span>" if count else ""}</a>'


def body(lines, names):
    """names: {client ID: name}"""
    if not lines:
        return "<p>Nothing new. When somebody gives you a task, or a file from another tool brings one, it stands here.</p>\n"
    return '<section class="box"><ul class="items">' + "".join(
        f'<li><div class="row"><strong>{escape(one["task"]["what"])}</strong>{"<span class=\"tag late\">New</span>" if one["new"] else ""}</div>'
        + (f'<p><a href="/clients/{one["task"]["client_id"]}">{escape(names.get(one["task"]["client_id"], one["task"]["client_id"]))}</a></p>' if one["task"]["client_id"] else "")
        + f'<p class="note">Due: {due_day(one["task"])}. Given by {escape(one["given_by"])} on {day(one["day"])}</p></li>\n' for one in lines) + '</ul></section>\n<p><a href="/tasks">Open all tasks</a></p>\n'
