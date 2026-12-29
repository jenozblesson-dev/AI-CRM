"""When a person takes back what the tool did alone, the tool saves who, when and why. If a person did it, nothing is asked.

There is no box for free text, because somebody could write a suspicion there. "Another reason" says no more on purpose.
"""
AI_WRONG, ANOTHER = "The AI was wrong", "Another reason"


def line_of(parts, client_id, what, on):
    """The line about the work that is taken back, or None when a person did it. on: the day of the opening or closing."""
    rows = [row for row in parts.database.rows("ai_saves") if row["client_id"] == client_id and row["what_was_done"].startswith(what) and row["undone"] == "No" and row["saved_on"].startswith(on)]
    return rows[-1] if rows else None


def reasons(parts):
    return parts.database.fields.parts["undos"].fields["why"].choices


def mistakes(parts):
    return parts.database.fields.parts["undos"].fields["undo_mistake"].choices


def what_is_missing(parts, line, why, mistake):
    """A sentence for the person, or None."""
    if line and why not in reasons(parts):
        return "Please choose if the AI was wrong."
    if line and why == AI_WRONG and mistake not in mistakes(parts):
        return "Please choose the kind of mistake."
    return None


def save(parts, db, line, why, mistake, who):
    """db: the open change in which the work is taken back."""
    if not line:
        return
    db.execute("UPDATE ai_saves SET undone = 'Yes' WHERE line_number = ?", [line["line_number"]])
    parts.database.add_inside(db, "undos", line_number=line["line_number"], undone_by=who, undone_at=parts.moment(), why=why, undo_mistake=mistake if why == AI_WRONG else None)


def of_line(parts, number):
    return next((row for row in parts.database.rows("undos") if row["line_number"] == number), None)


def in_words(row):
    return row["why"] + (f" ({row['undo_mistake']})" if row["undo_mistake"] else "")
