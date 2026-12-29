"""An application without a reply closes, and can come back for some months (section 7, step 6, and section 8)."""
from datetime import timedelta

from app import ai_record, checking, dates, log, rules, texts, undo
from app.pages import day

NO_REPLY, STOPPED, NOT_AHEAD = "No reply", "Client stopped", "Did not go ahead"
CLOSED, CAN_COME_BACK = "Closed", (NO_REPLY, STOPPED)
NOT_OPEN_YET, APPLICATION_CLOSED = "Not open yet", "Application closed"  # the client's status in the CRM
FROM_CLIENT, REMINDERS, LARGE_PRINT, NOT_RECORDED = "From client", ("M3", "M4"), "large print", "Not recorded"


def day_after(request):
    """The day on which an application closes when nobody replies to this request."""
    return request + timedelta(rules.Case(last_request=request)["close_after"])


def nothing_speaks_against(record, request, reminders, last_message):
    """The closing checks about reminders, replies and the CRM. The day and the stage are looked at before.
    reminders: which of the two went out since the request. last_message: the last M1 or M2."""
    return set(REMINDERS) <= set(reminders) and not came_after(record, last_message, request.isoformat()) and not crm_shows_something(record)


def crm_shows_something(record):
    """A support note other than large print, such as an agreed pause, or an open complaint."""
    return record.get("open_complaint") == "Yes" or any(LARGE_PRINT not in note["support"].lower() for note in record.get("support_notes", ()))


def came_after(record, message, since):
    """What the client wrote after this message of ours. The CRM keeps the contacts in the order in which they came."""
    contacts = record.get("contacts", [])
    start = next((place + 1 for place, one in enumerate(contacts) if message and one["contact_id"] == message["message_id"]), 0)
    return [one for one in contacts[start:] if one["direction"] == FROM_CLIENT and one["date"] >= since]


def a_file_waits(record):
    """A file from an email of the client still waits for a person in the CRM. It can be just what we asked for, so until then nothing goes out, is passed on or opens."""
    return bool(_waiting_since(record))


def _waiting_since(record):
    return min((one["date"] for one in record.get("contacts", ()) if one.get("files_waiting")), default=None)


def file_waits_too_long(record, today):
    """New Business is told, because it cannot wait for ever."""
    since = dates.day_of(_waiting_since(record))
    return bool(since) and today >= dates.add_working_days_or_weekdays(since, rules.value("file_waits", today))


def close(parts, db, application, because, who):
    """db: the open change in which the message is saved too."""
    db.execute("UPDATE applications SET stage = ?, closed_on = ?, closed_because = ? WHERE application_id = ?", [CLOSED, parts.today().isoformat(), because, application["application_id"]])
    for row in db.execute("SELECT * FROM findings WHERE application_id = ? AND decided_on IS NULL", [application["application_id"]]).fetchall():
        checking.close(parts, db, dict(row), "Nobody", checking.GONE)
    db.execute("DELETE FROM messages WHERE application_id = ? AND message_state = 'Waits for a person'", [application["application_id"]])
    log.add(parts, db, f"Closed the application: {because}", who, application, by=["close_after"] if because == NO_REPLY else ())
    originals = _originals(parts, application)
    if originals:
        checking.add(parts, db, application["application_id"], checking.ORIGINALS, originals, "Original papers", finding_code=f"originals:{parts.today().isoformat()}")
    parts.crm.set_status(application["client_id"], APPLICATION_CLOSED, application["application_id"])


def _originals(parts, application):
    """One task with two lists: papers that came by post, and papers for which nobody wrote it down. Nothing when no paper came by post."""
    record, lists = parts.crm.client(application["client_id"]), {"Yes": [], NOT_RECORDED: []}
    names = {who["person_id"]: who["full_name"] for who in record["people"]}
    for paper in record["papers"]:
        by_post = paper.get("original_by_post") or NOT_RECORDED
        if by_post != "No":
            lists[by_post].append(paper["type"] + (f" of {names[paper['person_id']]}" if paper["person_id"] in names else ""))
    return " ".join(texts.write(text, parts.today(), papers=", ".join(lists[key])) for key, text in (("Yes", "originals_send_back"), (NOT_RECORDED, "originals_check")) if lists[key])


def kept_long_enough(parts):
    """The closed applications that are older than the time in document 18, the oldest first. Nothing is deleted here."""
    today = parts.today()
    rows = [row for row in parts.database.rows("applications") if row["stage"] == CLOSED]
    old = [row for row in rows if dates.day_of(row["closed_on"]) < dates.months_before(today, rules.Case(closing=dates.day_of(row["closed_on"]))["keep_closed"])]
    return sorted(old, key=lambda row: row["closed_on"])


def can_come_back_until(application):
    """The last day on which an email of the client can open the application again. None when it stays closed."""
    closed = dates.day_of(application["closed_on"])
    return dates.months_before(closed, -rules.Case(closing=closed)["keep_closed"]) if application["closed_because"] in CAN_COME_BACK else None


def look_for_replies(parts, application):
    """A client who writes in time after the closing comes to the Head of New Business."""
    today, closed = parts.today(), dates.day_of(application["closed_on"])
    replies = []
    if application["closed_because"] in CAN_COME_BACK and dates.months_before(today, rules.Case(closing=closed)["keep_closed"]) <= closed:
        last = next((row for row in reversed(parts.database.rows("messages")) if row["application_id"] == application["application_id"] and row["kind"] == "M5"), None)
        read = {row["reply_id"] for row in parts.database.rows("replies")}  # such as the email in which the client stopped
        replies = [one for one in came_after(parts.crm.client(application["client_id"]), last, application["closed_on"]) if one["contact_id"] not in read]
    checking.sync(parts, application["application_id"], "reply:", [checking.ToLook(f"reply:{one['contact_id']}", checking.REPLY, texts.write(
        "reply_after_closing", today, day=day(one["date"]), closed=day(application["closed_on"]), because=application["closed_because"]), "Reply after closing") for one in replies[-1:]])


def line_of(parts, application, finding):
    """The line of the tool about this closing, or None when a person closed it."""
    return undo.line_of(parts, application["client_id"], ai_record.CLOSED, application["closed_on"]) if finding["finding_kind"] == checking.REPLY and application["closed_on"] else None


def words_of(parts, application, finding):
    """What the client wrote. The words stay in the CRM."""
    number = finding["finding_code"].partition(":")[2]
    return next((one["what_was_said"] for one in parts.crm.client(application["client_id"]).get("contacts", ()) if one["contact_id"] == number), None)


def open_again(parts, db, application, who):
    """The list is worked out again with today's dates, and all that is missing is asked for again."""
    number = application["application_id"]
    db.execute("UPDATE applications SET stage = ?, closed_on = NULL, closed_because = NULL WHERE application_id = ?", [checking.GOES_ON, number])
    db.execute("UPDATE needed_papers SET told_on = NULL WHERE application_id = ? AND state IN ('Needed', 'Not right')", [number])
    log.add(parts, db, "Opened the application again", who, number, by=["keep_closed"])
    parts.crm.set_status(application["client_id"], NOT_OPEN_YET, application["application_id"])
