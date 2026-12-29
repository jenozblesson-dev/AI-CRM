"""What a person may write to a client now (section 7, "What a person may write to the client in that time").

While a case is being checked, or while a question is open that a worry can stand behind, an adviser can send only the fixed answer. The Head of New
Business can write, and reads each time to phone the AML team first. So nobody tells a client by mistake that somebody was worried. The sentences are
the same for each of these cases, and do not say which one it is.
A refused try stands only in the reserved part of the record.
"""
from dataclasses import dataclass

from app import access, checking, reserve, rules, texts

ONLY_FIXED, FREE = "Only the fixed answer", "Free"


@dataclass(frozen=True)
class Now:
    """What a page shows to one person about writing to one client."""
    notice: str = ""  # stands above the message
    only: str = ""  # the fixed answer, when nothing else can go out


def framed(today, record, answer, subject="answer_subject"):
    return f"{texts.write(subject, today)}\n\n{texts.write('answer_frame', today, name=record['client']['main_contact'], answer=answer)}"


def fixed_answer(parts, record):
    return framed(parts.today(), record, texts.write("answer_while_checked", parts.today()))


def worry_can_stand_behind(parts, application):
    """Whether a question is open that could be passed to the AML team. It does not matter whether somebody did."""
    return any(row["application_id"] == application["application_id"] and checking.may_be_passed(row) for row in checking.open_ones(parts))


def _with_care(parts, application):
    return application["stage"] == checking.WITH_AML or worry_can_stand_behind(parts, application)


def allowed(parts, application, account):
    if access.of(account).leads:
        return FREE
    return ONLY_FIXED if _with_care(parts, application) else FREE


def notice(parts, application, account):
    """What the page says above the message. Empty when there is nothing to say."""
    today = parts.today()
    if not _with_care(parts, application):
        return ""
    return texts.write("phone_before_you_write" if access.of(account).leads else "only_the_fixed_answer", today, rules.Case(today=today))


def now(parts, application, account):
    can = allowed(parts, application, account)
    return Now(notice(parts, application, account), fixed_answer(parts, parts.crm.client(application["client_id"])) if can == ONLY_FIXED else "")


def check(parts, application, account, words=None):
    """Refuses what may not go out now. words: a message of a person. None for a prepared message or an explanation, which can never be the fixed answer."""
    can = allowed(parts, application, account)
    if can == FREE or can == ONLY_FIXED and words is not None and words == fixed_answer(parts, parts.crm.client(application["client_id"])):
        return
    with parts.database.change() as db:
        reserve.add(parts, db, reserve.NOT_WRITTEN, account["person"], application["application_id"])
    raise checking.NotPossible(notice(parts, application, account))
