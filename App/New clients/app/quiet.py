"""An application where nothing happened for a while comes under "Needs you", so that none is forgotten. Nothing closes or goes out by itself.

A step is a message that went out, something from the client, or a decision of a person. The page never says more than that nothing happened.
"""
from datetime import timedelta

from app import aml, checking, closing, dates, handover, log, messages, opening, rules, texts, writing

NOT_SHOWN = opening.OPEN, closing.CLOSED, handover.WITH_AML
FROM_A_PERSON = aml.APPROVED, aml.MORE  # an answer of the AML team is a decision of a person too


def waiting(parts):
    """[(application, the day of its last step)], the longest wait first."""
    today = parts.today()
    long_ago = today - timedelta(rules.value("look_again", today))
    lost = checking.lost(parts)
    rows = [(row, last_step(parts, row)) for row in parts.database.rows("applications") if row["stage"] not in NOT_SHOWN and row["application_id"] not in lost]
    return sorted(((row, day) for row, day in rows if day <= long_ago), key=lambda one: one[1])


def last_step(parts, application):
    of_this = lambda part: [row for row in parts.database.rows(part) if row["application_id"] == application["application_id"]]  # noqa: E731
    days = [application["received_on"]]
    days += [row["sent_on"] for row in of_this("messages") if row["message_state"] == messages.SENT]
    days += [one["date"] for one in parts.crm.client(application["client_id"]).get("contacts", ()) if one["direction"] == closing.FROM_CLIENT]
    days += [day for row in of_this("findings") for day in (row["decided_on"] if row["decided_by"] != "Nobody" else None, row["draft_on"])]
    days += [row["suggested_on"].partition(" ")[0] for row in of_this("suggestions")]
    days += [row["answered_on"] for row in of_this("aml_answers") if row["aml_answer"] in FROM_A_PERSON]
    days += [row["set_back_on"] for row in of_this("set_backs")] + [row["looked_on"] for row in of_this("looks_again")]
    return dates.day_of(max(filter(None, days)))


def sentence(parts):
    return texts.write("nothing_happened", parts.today(), rules.Case(today=parts.today()))


def decide(parts, application, account, send, words):
    """New Business writes to the client again, or looks at it later. Both count as a step."""
    words, who = words.replace("\r\n", "\n").strip(), account["person"]
    if send and not words:
        raise checking.NotPossible("Please write the message first.")
    if send:
        writing.check(parts, application, account, words)
    with parts.database.change() as db:
        db.execute("BEGIN IMMEDIATE")
        if send:
            messages.send_own(parts, db, application, parts.crm.client(application["client_id"]), words, who)
        else:
            parts.database.add_inside(db, "looks_again", application_id=application["application_id"], looked_on=parts.today().isoformat(), looked_by=who)
            log.add(parts, db, "Will look at it again later", who, application, by=["look_again"])
