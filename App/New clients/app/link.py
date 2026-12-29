"""What the CRM asks for its own pages (part 10 of the plan of the section). The CRM shows these answers and saves none of them.

Nothing here names the AML team, a call, a reserved step or the number of a pass.
"""
from app import access, checking, closing, handover, log, messages, opening, rules, status, texts
from app.pages import day, shown_text


def tasks(parts, account):
    """The items that need New Business, for "Tasks" and Home. An item ends only through the decision itself, so there is nothing here to end one."""
    return [_task(parts, one) for one in status.needs_you(parts, access.of(account))]


def _task(parts, one):
    application, name = one.application or {}, ""
    if application:
        name = parts.crm.client(application["client_id"])["client"]["client_name"]
    return dict(application_id=application.get("application_id"), client_id=application.get("client_id"), client_name=name, words=one.words, more=one.more,
                late=bool(application) and status.is_late(application, parts.today()), due_on=application.get("due_on"), address=one.address)


def clients(parts, account, client_id=None):
    """The status of each application, in the words that this person may read, and of each new client whose application has not started.
    Only such a client can still be undone in the CRM. After that, New Business closes the application."""
    may = access.of(account)
    if "K" not in may.groups or may.one_at_a_time and not client_id:
        return []
    lost = checking.lost(parts)
    started = [row for row in parts.database.rows("applications") if row["application_id"] not in lost]
    known = {row["client_id"] for row in started}
    waiting = [one for one in (*parts.crm.new_clients(), *parts.crm.not_confirmed()) if one not in known]
    return ([dict(client_id=row["client_id"], application_id=row["application_id"], status=access.shown_stage(may, row["stage"]), received_on=row["received_on"], missing=_missing(parts, may, row), can_be_undone=False)
             for row in started if client_id in (None, row["client_id"])]
            + [dict(client_id=one, application_id=None, status=access.shown_stage(may, checking.GOES_ON), received_on=None, missing=None, can_be_undone=True) for one in waiting if client_id in (None, one)])


def _missing(parts, may, application):
    """The names of the missing papers, or None when this person may not see them now."""
    if application["stage"] in (opening.OPEN, closing.CLOSED):
        return None
    started = handover.last_hand_over(parts, application["application_id"]) is not None
    rows = [row for row in messages.missing_of(status.of(parts, "needed_papers", application)) if may.sees_stages or row["type"] in access.ORDINARY]
    if any(access.seen(may, "needed_papers", row, application["stage"], started) is None for row in rows) or started and not may.sees_stages:
        return None
    names = {who["person_id"]: who["full_name"] for who in parts.crm.client(application["client_id"])["people"]}
    return [f"{row['type']} of {names[row['person_id']]}" if row["person_id"] in names else row["type"] for row in rows]


def copy_of(parts, account, client_id):
    """What this part holds about one person, for the PDF of the Data Protection Officer. None for everyone else, and when there is no application.
    What looks unusual is left out, because the MLRO is asked before the copy goes out."""
    may = access.of(account)
    application = next((row for row in parts.database.rows("applications") if row["client_id"] == client_id), None)
    if not may.one_at_a_time or not application:
        return None
    seen = access.seen(may, "applications", application, application["stage"], True)
    found = [dict(name="Application", rows=[["Application number", seen["application_id"]], ["Status", seen["stage"]], *([name, day(seen[key])] for name, key in (("Date received", "received_on"), ("Date opened", "opened_on"), ("Date closed", "closed_on")) if seen[key])])]
    fields = parts.database.fields.parts["form_details"].fields.values()
    read = next(iter(status.of(parts, "form_details", application)), {})
    form = [[field.name, shown_text(read[field.key], field.kind)] for field in fields if field.group in may.groups and field.key not in ("application_id", "paper_id", "ni_by_model", "ni_by_second") and read.get(field.key) is not None]
    sent = [[f"{day(row['sent_on'])}, {messages.KINDS.get(row['kind'], row['kind'])}", row["words"]] for row in status.of(parts, "messages", application) if row["message_state"] == messages.SENT]
    found += [dict(name=name, rows=rows) for name, rows in (("Application form", form), ("Messages to the client", sent)) if rows]
    with parts.database.change() as db:
        log.add(parts, db, "Made a copy of the data for one person", account["person"], application)
    return dict(first=texts.write("before_a_copy", parts.today(), rules.Case(today=parts.today())), parts=found)
