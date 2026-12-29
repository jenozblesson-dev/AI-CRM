"""Who may see what. It goes by a person's job, as in the CRM.

K  stage, dates, papers we wait for      N  what looks unusual, differences in ownership
L  application details                   O  messages to and from the applicant
M  National Insurance number             P  what the AI did alone, second checks
AJ the real stage, the checks, and which papers the portal asks for: New Business and the AML team only
"""
from dataclasses import dataclass, replace

from app import needs

PORTAL, OPEN, CLOSED = "AJ", "Open", "Closed"
HIDDEN = "person_id", "wrong", "paper_id", "wrong_times", "came_again", "asked_by", "ask_on_portal"


@dataclass(frozen=True)
class Access:
    groups: frozenset = frozenset()
    checks: bool = False  # decides on what the tool could not decide: New Business only
    tests: bool = False  # runs the practice set
    leads: bool = False  # opens a closed application again, sets an opened account back, ends an application
    asks_new_business: bool = False  # Customer Services: sees names of ordinary papers only, so that a paper for the AML team looks like any other
    reads_the_record: bool = False  # who did what, without the reserved part: the Head of Compliance only
    reads_the_reserved_part: bool = False  # steps that show a worry about a client: the MLRO and the deputy only
    asks_the_mlro_first: bool = False  # reads, for every application, to ask the MLRO before giving out a copy of the data
    one_at_a_time: bool = False  # the Data Protection Officer looks at one person, and never at a list

    @property
    def sees_stages(self):
        """New Business and the AML team only. All others read one simple status."""
        return PORTAL in self.groups


SERVICE, AML = Access(frozenset("K"), asks_new_business=True), Access(frozenset("KLNO") | {PORTAL})
DECIDES_ON_REPORTS = replace(AML, reads_the_reserved_part=True)
NOTHING = Access()

JOBS = {
    "New Business adviser": Access(frozenset("KLMNO") | {PORTAL}, checks=True),
    "Head of New Business": Access(frozenset("KLMNOP") | {PORTAL}, checks=True, tests=True, leads=True),
    "New joiner in Customer Services": SERVICE,
    "Customer Services adviser": SERVICE,
    "Customer Services team leader": SERVICE,
    "Client Care desk lead": SERVICE,
    "Complaint handler": SERVICE,
    "Complaints Manager": SERVICE,
    "Head of Customer Services": SERVICE,
    "AML Analyst": AML,
    "Senior AML Analyst and deputy MLRO": DECIDES_ON_REPORTS,
    "Money Laundering Reporting Officer (MLRO)": DECIDES_ON_REPORTS,
    "Head of Compliance": Access(frozenset("KP"), reads_the_record=True),
    "Data Protection Officer": Access(frozenset("KLMNO"), one_at_a_time=True, asks_the_mlro_first=True),
}


ORDINARY = needs.PHOTO, needs.ADDRESS
ONE_MORE_PAPER = "One more paper. Ask New Business"
IN_PROGRESS, IS_OPEN, IS_CLOSED = "Application in progress", "Client, open", "Application closed"  # all that others read about the stage


def shown_stage(may, stage):
    """Everyone outside New Business and the AML team reads one status until the end, the same for every client. So no change of stage can be a hint."""
    if may.sees_stages:
        return stage
    return {OPEN: IS_OPEN, CLOSED: IS_CLOSED}.get(stage, IN_PROGRESS)


def seen(may, part, row, stage, started):
    """A row as this person may see it, for each page, each answer and each spreadsheet, or None. The groups are looked at before.
    stage: of the application. started: whether its checks started once. From then on, others see no list, because the AML team may have asked for something on it."""
    row = dict(row)
    if part == "findings":
        return row if may.checks else None
    if may.sees_stages:
        return row
    if part == "applications":
        return dict.fromkeys(row) | {key: row[key] for key in ("row", "application_id", "client_id", "received_on", "opened_on", "closed_on") if key in row} | {"stage": shown_stage(may, stage)}
    if part == "replies":  # what a reply was about can be a worry
        return row | {"reply_kind": None, "done_with_it": None}
    if part != "needed_papers":
        return row
    if started or stage in (OPEN, CLOSED):
        return None
    if not may.asks_new_business or row["type"] in ORDINARY:
        return row | {"asked_by": None, "ask_on_portal": None}
    return row | dict.fromkeys(HIDDEN) | {"type": ONE_MORE_PAPER}


def of(account):
    """A job that is not in the table sees nothing."""
    return JOBS.get(account["job"], NOTHING)
