"""The pages of the section "New clients". The CRM signs people in and puts its header and menu around these pages (app/section.py).

Every text from a record is made safe before it reaches the browser. The addresses here have no /new-clients in front, because section.py adds it.
"""
import json
import logging
import mimetypes
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from app import access, accounts, again, aipage, aml, answers, byhand, checking, checkpage, closing, copypage, crm, database, dates, early, fields, files, gate, handover, library, link, log, messagepage, messages, model, needs, opening, pages, policy, quiet, reading, recordpage, replies, reportpdf, reserve, reservedpage, rules, second_checks, status, statuspage, steps, testcopy, testpage, testruns, texts, thecall, undo, views, writing
from app.pages import facts, shown, table

PROJECT = Path(__file__).resolve().parent.parent
STAFF = PROJECT.parent / "Shared" / "company-staff.xlsx"
TODAY = date(2027, 1, 4)  # the fixed day of the company's fact sheet
EVERY = 60  # seconds between two rounds of the loop

LOCKED = "You can ask about company documents and connected tools here. Client records are not open to your team."  # the words of the CRM
NOTHING_FOUND = "I can't find this in the records you can open."
FILE_IS_HELD = "Another program has this file open at the moment, so this step did not end. Please open the page again in a minute, and look if it was done."
NOT_COMPLETE = "The answer about the form was not complete. Please open the page again."
NOT_SAVED = "An entry could not be saved."  # always the same line, so that the log does not show which step it was
VIEWS = ("/applications", "Applications"), ("/please-check", "Please check"), ("/messages", "Messages")
PRACTICE = '<p class="note">Practice version: {} are prepared practice answers.</p>\n'
REFUSED_CLICKS = dict.fromkeys((checking.OPENING, checking.SET_BACK), "Open the account") | {checking.REPLY: "Open the application again"}


class NobodyNamed(Exception):
    """The CRM named no person, or one whose account is closed."""


class NoApplications(Exception):
    def __init__(self, account):
        self.account = account


class NotFound(Exception):
    """Also used for what a person may not see, so that nobody can find out that it exists."""
    def __init__(self, account):
        self.account = account


@dataclass
class Parts:
    """What the app is made of. A test can look at each one."""
    database: database.Database
    crm: crm.StandIn
    aml: aml.StandIn
    policy: policy.StandIn
    staff: accounts.Staff
    today: object  # gives the date. Only a test copy can move it
    runs: testruns.TestRuns
    outbox: Path  # the letters. No real message is ever sent
    pictures: Path  # the parts of scanned forms that a person must look at. Each one is deleted after the decision
    ask: object = model.ask  # the AI model. The code tests put a pretend one here
    read: object = lambda *given: reading.read_form(*given)  # the test copy puts the right answers here
    copy: testcopy.TestCopy = None  # the test copy with its own clock
    aml_away: handover.Away = None  # since when the AML agent cannot be reached
    account_waits: set = field(default_factory=set)  # the applications whose account could not be made the last time
    ai_stopped: bool = False  # the AI model did not answer the last time
    clock: object = time.time

    def read_by_a_person(self, db, application):
        replies.read_by_a_person(self, db, application, self.crm.client(application["client_id"]))

    def prepare_the_last_message(self, db, application):
        messages.prepare_the_last_message(self, db, application, self.crm.client(application["client_id"]))

    def moment(self, when=None):
        """The company's day with the time of this laptop, such as 2027-01-04 09:14:05."""
        return f"{self.today().isoformat()} {datetime.fromtimestamp(self.clock() if when is None else when):%H:%M:%S}"


def create_app(parts):
    clock = lambda: parts.clock()  # noqa: E731
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    @app.middleware("http")
    async def everything_is_recorded(request, call_next):
        answer = await call_next(request)
        account = named(request)
        route = getattr(request.scope.get("route"), "path", None)
        await run_in_threadpool(views.after, parts, account, request.method, request.url.path, route, request.path_params, answer.status_code)
        return answer

    def named(request):
        """The person that the CRM names, or None. A closed account, or a new job, counts at once."""
        return parts.staff.get(request.headers.get("X-Person"))

    def practice_note():
        named = [words for part, stand_in, words in ((parts.crm, crm.StandIn, "the client records"), (parts.aml, aml.StandIn, "the answers of the checks"), (parts.policy, policy.StandIn, "the new account")) if isinstance(part, stand_in)]
        return PRACTICE.format(" and ".join([", ".join(named[:-1]), named[-1]] if named[1:] else named)) if named else ""

    def page(title, body, account=None, tab="/applications"):
        may = access.of(account) if account else access.NOTHING
        views = VIEWS if may.checks and tab in dict(VIEWS) else ()
        warnings = "".join(pages.message(one) for one in library.problems(parts.today())) if "K" in may.groups else ""
        return pages.page(title, (warnings + practice_note() if "K" in may.groups else "") + body, views, tab, pages.PLACES.get(tab, "New clients"))

    def person(request: Request):
        account = named(request)
        if not account:
            raise NobodyNamed
        return account

    def reader(account=Depends(person)):
        """A person who may see applications."""
        if "K" not in access.of(account).groups:
            raise NoApplications(account)
        return account

    def checker(account=Depends(person)):
        """New Business. For all others these pages do not exist."""
        if not access.of(account).checks:
            raise NotFound(account)
        return account

    def tester(account=Depends(person)):
        if not access.of(account).tests:
            raise NotFound(account)
        return account

    @app.exception_handler(NobodyNamed)
    def nobody_named(request, error):
        return PlainTextResponse(LOCKED, status_code=403)

    @app.exception_handler(NoApplications)
    def no_applications(request, error):
        return HTMLResponse(page("New clients", f"<p>{LOCKED}</p>\n", error.account), status_code=403)

    @app.exception_handler(crm.NotReached)
    def crm_not_reached(request, error):
        return HTMLResponse(page("The CRM", pages.message(texts.write("crm_not_reached", parts.today())), named(request)), status_code=503)

    @app.exception_handler(crm.UnknownClient)
    def client_is_lost(request, error):
        return HTMLResponse(page("Not found", f"<p>{escape(NOTHING_FOUND)}</p>\n", named(request)), status_code=404)

    @app.exception_handler(files.Held)
    def file_is_held(request, error):
        return HTMLResponse(page("One moment", pages.message(FILE_IS_HELD), named(request)), status_code=503)

    @app.exception_handler(NotFound)
    def not_found(request, error):
        return HTMLResponse(page("Not found", f"<p>{escape(NOTHING_FOUND)}</p>\n", error.account), status_code=404)

    @app.exception_handler(HTTPException)
    def no_such_address(request, error):
        """The same answer as for a page that this person may not see, so that nobody can tell the two apart."""
        account = named(request)
        return not_found(request, NotFound(account)) if account else nobody_named(request, error)

    # What the CRM asks for its own pages. The answers are JSON

    @app.get("/link/ready")
    def ready():
        return {"ready": True, "practice": bool(practice_note())}

    @app.get("/link/tasks")
    def tasks(account=Depends(person)):
        return {"tasks": link.tasks(parts, account)}

    @app.get("/link/clients")
    def clients(client_id: str = None, account=Depends(person)):
        return {"clients": link.clients(parts, account, client_id)}

    @app.get("/link/copy/{client_id}")
    def copy_for_one_person(client_id: str, account=Depends(person)):
        found = link.copy_of(parts, account, client_id)
        if not found:
            raise NotFound(account)
        return found

    @app.get("/link/form/{form_id}")
    def rest_of_a_form(form_id: str, account=Depends(checker)):
        """For the page of the CRM on which a person confirms the scan."""
        found = early.values(parts, form_id)
        return {"ready": found is not None, "values": found or []}

    @app.post("/link/form/{form_id}")
    async def rest_was_confirmed(form_id: str, request: Request, account=Depends(checker)):
        return await run_in_threadpool(keep_the_rest, form_id, account, await request.body())

    def keep_the_rest(form_id, account, body):
        if early.values(parts, form_id) is None:
            raise NotFound(account)
        try:
            sent = json.loads(body)
            values, seconds = {str(key): str(value) for key, value in sent["values"].items()}, max(0, float(sent["seconds"] or 0))
        except (ValueError, KeyError, TypeError, AttributeError):
            return JSONResponse({"problem": NOT_COMPLETE}, status_code=422)
        try:
            early.answer(parts, form_id, values, seconds, account)
        except checking.NotPossible as problem:
            return JSONResponse({"problem": str(problem)}, status_code=422)
        return {}

    @app.get("/form/{form_id}/{key}")
    def picture_of_a_waiting_form(form_id: str, key: str, account=Depends(checker)):
        if not any(one["key"] == key and one["picture"] for one in early.values(parts, form_id) or ()):
            raise NotFound(account)
        return whole_file(early.picture_of(parts, form_id, key), files.PICTURE)

    # Applications

    def rows_for(account, find=""):
        """Each application with its client from the CRM. This tool keeps no copy of names."""
        wanted, found, lost = find.lower().split(), [], checking.lost(parts)
        for application in parts.database.rows("applications"):
            if application["application_id"] in lost:
                continue
            client = parts.crm.client(application["client_id"])["client"]
            text = f"{application['application_id']} {client['client_id']} {client['client_name']}".lower()
            if all(word in text for word in wanted):
                found.append((application, client))
        return found

    def find_form(words=""):
        return f"""<form method="get" action="/applications" class="bar"><label>Find an application
<input name="find" size="40" value="{escape(words)}"></label><button>Find</button></form>
<p class="note">Type a name, a client number or an application number.</p>
"""

    @app.get("/", response_class=HTMLResponse)
    @app.get("/applications", response_class=HTMLResponse)
    def applications(find: str = "", account=Depends(reader)):
        may, words = access.of(account), find.strip()
        if may.one_at_a_time and not words:
            return page("Applications", find_form() + "<p>You can look at one client at a time.</p>\n", account, "/applications")
        rows = rows_for(account, words)
        if not rows:
            result = f"<p>{escape(NOTHING_FOUND)}</p>\n"
        elif may.one_at_a_time and len(rows) > 1:
            result = f"<p>{len(rows)} applications fit. You can look at one client at a time, so please type the full name or the client number.</p>\n"
        else:
            counts = Counter(row["stage"] for row, _ in rows) if may.sees_stages else {}
            line = ", ".join(f"{counts[stage]} {in_a_sentence(stage)}" for stage in parts.database.fields.parts["applications"].fields["stage"].choices if counts.get(stage))
            result = f"<p>{len(rows)} application{'' if len(rows) == 1 else 's'}{': ' + line if line else ''}</p>\n" + statuspage.applications(parts, rows, may)
        waits = statuspage.needs_new_business(parts, may) if may.checks else ""
        if may.checks and (lost := checking.lost(parts)):
            waits = pages.message(texts.write("lost_in_the_crm", parts.today(), clients=", ".join(f"{client} ({number})" for number, client in lost.items()))) + waits
        return page("Applications", waits + find_form(words) + result, account, "/applications")

    @app.get("/client/{client_id}")
    def of_client(client_id: str, account=Depends(reader)):
        """The CRM links here from the page of a client."""
        number = next((row["application_id"] for row in parts.database.rows("applications") if row["client_id"] == client_id), None)
        if not number:
            raise NotFound(account)
        return RedirectResponse(f"/applications/{number}", status_code=303)

    @app.get("/applications/{application_id}", response_class=HTMLResponse)
    def application(application_id: str, account=Depends(reader)):
        rows = [row for row in rows_for(account) if row[0]["application_id"] == application_id]
        if not rows:
            raise NotFound(account)
        found, client = rows[0]
        may = access.of(account)
        body = f"<p class=\"why\">{escape(status.sentence(parts, found, may))}</p>\n" + (statuspage.path(parts, found) if may.sees_stages else "")
        groups = may.groups
        if may.asks_the_mlro_first:
            body += f"<p>{escape(texts.write('before_a_copy', parts.today(), rules.Case(today=parts.today())))}</p>\n"
        if may.checks and status.form_waits(parts, found):
            body += f'<p><a href="/applications/{application_id}/form-by-hand">Fill in the form by hand</a></p>\n'
        body += facts([("Application number", shown(found["application_id"])), ("Client ID", f'<a href="crm:/clients/{escape(client["client_id"])}">{escape(client["client_id"])}</a>'), ("Client type", shown(client["client_type"])),
                       *([("Product", shown(client["product"]))] if "L" in groups else []), ("Stage" if may.sees_stages else "Status", access.shown_stage(may, found["stage"])),
                       ("Date received", shown(found["received_on"], "date")), *([("Date due", statuspage.due(parts, found, may))] if may.sees_stages else [])])
        body += needed(found, account)
        if "L" in groups:
            body += "<h2>Application details</h2>\n" + form_details(application_id, may)
        if "O" in groups:
            contacts = parts.crm.client(client["client_id"]).get("contacts", ())
            body += "<h2>Messages and replies</h2>\n" + messagepage.of_application(
                [row for row in status.of(parts, "messages", found) if row["message_state"] == messages.SENT], again.emails(found, {"contacts": contacts}))
        if may.checks:
            body += f'<p><a href="/applications/{application_id}/write">Write to the client</a></p>\n'
            if found["stage"] not in (opening.OPEN, closing.CLOSED) and closing.a_file_waits(parts.crm.client(client["client_id"])):
                body += f'<p><a href="{crm.PLEASE_CHECK}" target="_blank">Look at the file of the client in the CRM</a></p>\n'
        if "M" in groups and form_file(client["client_id"]):
            body += f'<p><a href="{checkpage.FORM_ADDRESS.format(application_id)}" target="_blank">Open the whole form</a></p>\n'
        if may.leads:
            body += pages.leads_form(found, found["stage"] == opening.OPEN, found["stage"] == closing.CLOSED, opening.reasons(parts), *((undo.reasons(parts), undo.mistakes(parts)) if opening.line_of(parts, found) else ((), ())))
        return page(client["client_name"], body, account, "/applications")

    def already_done(application_id, account):
        """Another person was first."""
        return page("Already done", pages.message(checkpage.DONE_ALREADY) + f'<p><a href="/applications/{application_id}">Back to the application</a></p>\n', account, "/applications")

    def for_the_lead(application_id, account):
        row = next((row for row in parts.database.rows("applications") if row["application_id"] == application_id), None)
        if not row or not access.of(account).leads:
            raise NotFound(account)
        return row

    @app.post("/applications/{application_id}/set-back", response_class=HTMLResponse)
    def set_back(application_id: str, reason: str = Form(""), why: str = Form(""), mistake: str = Form(""), account=Depends(person)):
        try:
            opening.set_back(parts, for_the_lead(application_id, account), account, reason, why, mistake)
        except checking.NotPossible as problem:
            return page("Set an account back", pages.message(str(problem)) + f'<p><a href="/applications/{application_id}">Back to the application</a></p>\n', account, "/applications")
        except checking.AlreadyDone:
            return already_done(application_id, account)
        return RedirectResponse(f"/applications/{application_id}", status_code=303)

    @app.post("/applications/{application_id}/did-not-go-ahead", response_class=HTMLResponse)
    def did_not_go_ahead(application_id: str, account=Depends(person)):
        """The Head of New Business can end each application that is not open, at any time. So the button is no hint. A person writes to the client."""
        row = for_the_lead(application_id, account)
        with parts.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            row = dict(db.execute("SELECT * FROM applications WHERE application_id = ?", [application_id]).fetchone())
            ends = row["stage"] not in (opening.OPEN, closing.CLOSED)
            if ends:
                closing.close(parts, db, row, closing.NOT_AHEAD, account["person"])
        return RedirectResponse(f"/applications/{application_id}", status_code=303) if ends else already_done(application_id, account)

    def needed(application, account):
        """One row for each person and paper, with what is wrong. What is right stands last."""
        application_id = application["application_id"]
        rows = [row for row in parts.database.rows("needed_papers") if row["application_id"] == application_id]
        may, heading = access.of(account), "<h2>What we need</h2>\n"
        started = handover.last_hand_over(parts, application_id) is not None
        if not rows and may.sees_stages:
            return heading + "<p>The list is not made yet.</p>\n"
        names = {who["person_id"]: who["full_name"] for who in parts.crm.client(application["client_id"])["people"]}
        rows.sort(key=lambda row: (needs.NOT_RIGHT, needs.NEEDED, needs.RECEIVED, needs.GOOD).index(row["state"]))
        columns = ["Whose", "What", "State", "What is wrong"]
        rows = [row for row in (access.seen(may, "needed_papers", row, application["stage"], started) for row in rows) if row]
        if not rows:
            return ""
        lines = [[escape(names.get(row["person_id"], "The client")), escape(row["type"]), row["state"], escape(row["wrong"] or "")] for row in rows]
        if access.PORTAL in may.groups:
            columns.append("Ask the client on the portal")
            for line, row in zip(lines, rows):
                line.append(row["ask_on_portal"] + (pages.portal_button(application_id, row) if may.checks and row["ask_on_portal"] == needs.YES else ""))
        return heading + table(columns, lines, "What we need")

    @app.post("/applications/{application_id}/not-on-the-portal", response_class=HTMLResponse)
    def not_on_the_portal(application_id: str, type: str = Form(), person_id: str = Form(""), account=Depends(checker)):
        """New Business can change a yes to a no. There is no way back."""
        with parts.database.change() as db:
            if not db.execute("UPDATE needed_papers SET ask_on_portal = ? WHERE application_id = ? AND type = ? AND COALESCE(person_id, '') = ? AND ask_on_portal = ?", [needs.NO, application_id, type, person_id, needs.YES]).rowcount:
                if not db.execute("SELECT 1 FROM needed_papers WHERE application_id = ? AND type = ? AND COALESCE(person_id, '') = ? AND ask_on_portal = ?", [application_id, type, person_id, needs.NO]).fetchone():
                    raise NotFound(account)
                return already_done(application_id, account)
            log.add(parts, db, "Changed the list of what we need", account["person"], application_id)
        return RedirectResponse(f"/applications/{application_id}", status_code=303)

    def form_details(application_id, may):
        """The parts of the form that this person may see. A part that the product does not need, or that is empty, is not listed."""
        read = next((row for row in parts.database.rows("form_details") if row["application_id"] == application_id), None)
        if not read:
            return "<p>The application form is not read yet.</p>\n"
        waiting = {row["form_field"] for row in checking.open_ones(parts) if row["application_id"] == application_id and may.checks}
        groups = may.groups
        listed = [f for f in parts.database.fields.parts["form_details"].fields.values() if f.group in groups & {"L", "M"} and f.key not in ("application_id", "paper_id", "ni_by_model", "ni_by_second")]
        return facts([(f.name, "A person checks this now" if f.key in waiting else shown(read[f.key], f.kind)) for f in listed if f.key in waiting or read[f.key] is not None])

    def form_file(client_id):
        paper = steps.latest_form(parts.crm.client(client_id))
        return parts.crm.file_of(client_id, paper["paper_id"]) if paper else None

    @app.get("/applications/{application_id}/form")
    def whole_form(application_id: str, account=Depends(reader)):
        """The form holds the National Insurance number, so only those who may see that can open it."""
        row = next((row for row in parts.database.rows("applications") if row["application_id"] == application_id), None)
        file = form_file(row["client_id"]) if row and "M" in access.of(account).groups else None
        if not file:
            raise NotFound(account)
        return whole_file(file, files.PAPER)

    def write_page(row, account, words="", message=""):
        now = writing.now(parts, row, account)
        return page("Write to the client", messagepage.write(row["application_id"], parts.crm.client(row["client_id"])["client"], now, words, refusal(now, message)), account, "/applications")

    def refusal(now, message):
        """The sentence about what can go out stands on the page anyway, so it is not there twice."""
        return pages.message("" if message == now.notice else message)

    def application_to_write_about(application_id, account):
        row = next((row for row in parts.database.rows("applications") if row["application_id"] == application_id), None)
        if not row:
            raise NotFound(account)
        return row

    @app.get("/applications/{application_id}/write", response_class=HTMLResponse)
    def write_to_the_client(application_id: str, account=Depends(checker)):
        return write_page(application_to_write_about(application_id, account), account)

    @app.post("/applications/{application_id}/write", response_class=HTMLResponse)
    def send_own_message(application_id: str, words: str = Form(""), account=Depends(checker)):
        row = application_to_write_about(application_id, account)
        try:
            messages.write_own(parts, row, account, words)
        except checking.NotPossible as problem:
            return write_page(row, account, words, str(problem))
        return RedirectResponse(f"/applications/{application_id}", status_code=303)

    # A form that waits for the AI

    def waiting_form(application_id, account):
        row = next((row for row in parts.database.rows("applications") if row["application_id"] == application_id), None)
        if not row:
            raise NotFound(account)
        return row, parts.crm.client(row["client_id"])["client"]

    @app.get("/applications/{application_id}/form-by-hand", response_class=HTMLResponse)
    def form_by_hand(application_id: str, account=Depends(checker)):
        row, client = waiting_form(application_id, account)
        if not status.form_waits(parts, row):
            return already_done(application_id, account)
        return page("Fill in the form by hand", byhand.page(parts, row, client, None), account, "/applications")

    @app.post("/applications/{application_id}/form-by-hand", response_class=HTMLResponse)
    async def save_form_by_hand(application_id: str, request: Request, account=Depends(checker)):
        given = await request.form()
        return await run_in_threadpool(save_by_hand, application_id, account, given)

    def save_by_hand(application_id, account, given):
        row, client = waiting_form(application_id, account)
        if not status.form_waits(parts, row):
            return already_done(application_id, account)
        try:
            byhand.save(parts, row, account, given)
        except checking.NotPossible as problem:
            return page("Fill in the form by hand", byhand.page(parts, row, client, given, pages.message(str(problem))), account, "/applications")
        except checking.AlreadyDone:
            return already_done(application_id, account)
        return RedirectResponse(f"/applications/{application_id}", status_code=303)

    # Please check

    opened = {}  # {(sign-in name, finding): when this person last opened it}

    def finding_and_client(finding_id, account):
        finding = checking.one(parts, finding_id)
        if not finding:
            raise NotFound(account)
        return finding, parts.crm.client(application_of(finding)["client_id"])["client"]

    def application_of(finding):
        return next(row for row in parts.database.rows("applications") if row["application_id"] == finding["application_id"])

    @app.get("/please-check", response_class=HTMLResponse)
    def please_check(done: str = "", account=Depends(checker)):
        lost = checking.lost(parts)
        rows = [finding_and_client(row["finding_id"], account) for row in checking.open_ones(parts) if row["application_id"] not in lost]
        return page("Please check", pages.message({"already": checkpage.DONE_ALREADY, "soon": checkpage.PREPARED_SOON}.get(done, "")) + checkpage.listed(rows), account, "/please-check")

    @app.get("/please-check/{finding_id}", response_class=HTMLResponse)
    def check_one(finding_id: str, account=Depends(checker)):
        finding, client = finding_and_client(finding_id, account)
        if finding["decided_on"]:
            return RedirectResponse("/please-check?done=already", status_code=303)
        opened[account["name"], finding_id] = clock()
        return check_page(finding, client, account)

    def check_page(finding, client, account, message="", given=None):
        if finding["finding_kind"] == checking.TO_SORT:
            row = application_of(finding)
            email = replies.email_of(parts, row, finding)
            return page(finding["finding_kind"], checkpage.what_it_is_about(finding, client, email, replies.MEANS, replies.PAPERS, replies.brought_papers(email), answer_by(finding, row), pages.message(message)), account, "/please-check")
        row, email = application_of(finding), (finding["finding_code"] or "").startswith(replies.CODE)
        reply = closing.words_of(parts, row, finding) if finding["finding_kind"] == checking.REPLY else (replies.email_of(parts, row, finding) or {}).get("what_was_said") if email else None
        draft = answers.prepared(parts, row, finding)
        whose = next((who["full_name"] for who in parts.crm.client(client["client_id"])["people"] if who["person_id"] == finding["change_of"]), None) if finding["change_of"] else None
        change = checkpage.NewDetail(whose, held := replies.held(parts, row, finding), replies.as_shown(finding["form_field"], held), finding["form_field"] in replies.IN_THE_CRM) if finding["finding_kind"] == checking.CHANGE and finding["by_model"] else None
        only_the_head = handover.only_for_the_head(parts, row, finding)
        leads, given = access.of(account).leads, given or {}
        call = thecall.fields(parts, finding, given) if only_the_head and leads else ""
        due = answer_by(finding, row) if finding["finding_kind"] == checking.QUESTION else None
        readings = checking.readings(parts, finding) if finding["finding_kind"] == checking.VALUE else ()
        now = writing.now(parts, row, account)
        section = answers.section_of(parts, row, parts.crm.client(client["client_id"]), draft) if draft else None
        warning = texts.write("draft_names_our_review", parts.today()) if draft and answers.names_our_review(draft.words) else ""
        return page(finding["finding_kind"], checkpage.item(finding, client, parts.database.fields, checking.picture_of(parts, finding).exists(), readings, refusal(now, message) if finding["finding_kind"] in answers.LINE else pages.message(message), reply, leads, draft, due, change, undo.mistakes(parts) if closing.line_of(parts, row, finding) else (), only_the_head, call, given.get("reason", ""), now, section, warning, answers.reason_has_passed(parts, row, finding)), account, "/please-check")

    def answer_by(finding, row):
        try:
            return f"Please answer by {pages.day(replies.due_on(finding, parts, row).isoformat())}."
        except rules.NoRule as gap:
            return texts.no_rule(parts.today(), gap)

    @app.get("/please-check/{finding_id}/picture")
    def picture(finding_id: str, account=Depends(checker)):
        finding, _ = finding_and_client(finding_id, account)
        file = checking.picture_of(parts, finding)
        if not file.exists():
            raise NotFound(account)
        return whole_file(file, files.PICTURE)

    @app.get("/please-check/{finding_id}/paper")
    def paper_of_finding(finding_id: str, account=Depends(checker)):
        finding, client = finding_and_client(finding_id, account)
        if not finding["paper_id"]:
            raise NotFound(account)
        file = parts.crm.file_of(client["client_id"], finding["paper_id"])
        return whole_file(file, files.PAPER)

    @app.post("/please-check/{finding_id}", response_class=HTMLResponse)
    def decide(finding_id: str, answer: str = Form(""), other: str = Form(""), use: str = Form(""), choice: str = Form(""), reason: str = Form(""), send: str = Form(""), words: str = Form(""), before: str = Form(""), mistake: str = Form(""), kinds: list[str] = Form([]),
               phoned_by: str = Form(""), spoke_to: str = Form(""), phoned_day: str = Form(""), phoned_time: str = Form(""), account=Depends(checker)):
        finding, client = finding_and_client(finding_id, account)
        given, call = dict(reason=reason, phoned_by=phoned_by, spoke_to=spoke_to, phoned_day=phoned_day, phoned_time=phoned_time), None
        when = opened.get((account["name"], finding_id))
        passes_on = choice == checking.TO_AML and checking.may_be_passed(finding)
        if (when is None or finding["finding_kind"] == checking.CONTACT) and not passes_on:  # nobody decides on what they have not opened, but a worry always counts
            return RedirectResponse(f"/please-check/{finding_id}", status_code=303)
        try:
            if finding["finding_kind"] in checking.FOR_THE_HEAD and not access.of(account).leads:
                raise checking.NotPossible(checking.ONLY_THE_HEAD)
            if finding["finding_kind"] == checking.OPENING:
                if stopped := library.problems(parts.today()):
                    raise checking.NotPossible(stopped[0])
                if choice not in [one.key for one in checking.choices(finding)]:
                    raise checking.NotPossible("This account cannot be opened by a click.")
                opening.by_person(parts, application_of(finding), finding, account, when)
                return RedirectResponse(f"/applications/{finding['application_id']}", status_code=303)
            if passes_on:
                try:
                    handover.pass_by_person(parts, finding, account)
                except Exception:  # whatever happens, this person must read whom to phone. The log does not say what could not be saved
                    logging.error(NOT_SAVED)
                return page("Phone first", pages.message(texts.write("suspicion", parts.today(), rules.Case(today=parts.today()))) + '<p><a href="/please-check">Back to the list</a></p>\n', account, "/please-check")
            if handover.only_for_the_head(parts, application_of(finding), finding):
                if not access.of(account).leads:
                    raise checking.NotPossible(checking.ONLY_THE_HEAD_NOW)
                call = thecall.read(parts, finding, given)
            if finding["finding_kind"] == checking.TO_SORT:
                if replies.choose(parts, application_of(finding), finding, account, kinds):
                    return RedirectResponse("/please-check?done=soon", status_code=303)
            elif send and finding["finding_kind"] in answers.LINE:
                answers.decide(parts, application_of(finding), finding, account, send == "yes", words, when)
            elif finding["finding_kind"] == checking.CHANGE and finding["by_model"]:
                replies.confirm(parts, application_of(finding), finding, account, words, use == "yes", before, when)
            elif finding["finding_kind"] in checkpage.FOUND:
                checking.decide_found(parts, application_of(finding), finding, account, choice, reason, when, mistake, call, answers.reason_has_passed(parts, application_of(finding), finding))
            elif finding["finding_kind"] != checking.VALUE:
                checking.decide_form(parts, finding, account, use == "yes", call)
            elif not answer or answer == "other" and not other.strip():
                raise checking.NotPossible("Please choose or type what stands on the form.")
            else:
                checking.decide_value(parts, application_of(finding), finding, account, {"other": other, "empty": ""}.get(answer, answer), when)
        except checking.NotPossible as problem:
            if finding["finding_kind"] in REFUSED_CLICKS:
                views.refused(parts, account, finding, REFUSED_CLICKS[finding["finding_kind"]])
            return check_page(finding, client, account, str(problem), given)
        except sqlite3.Error:
            logging.error(NOT_SAVED)
            return check_page(finding, client, account, "This could not be saved. The question is still open.", given)
        except checking.AlreadyDone:
            return RedirectResponse("/please-check?done=already", status_code=303)
        waiting = [row for row in checking.open_ones(parts) if row["application_id"] == finding["application_id"] and row["finding_kind"] != checking.CONTACT]
        return RedirectResponse(f"/please-check/{waiting[0]['finding_id']}" if waiting else "/please-check", status_code=303)

    # Nothing happened for a while

    def quiet_one(application_id, account, message=""):
        row = next((row for row, _ in quiet.waiting(parts) if row["application_id"] == application_id), None)
        if not row:
            raise NotFound(account)
        questions = [one for one in checking.open_ones(parts) if one["application_id"] == application_id]
        later = texts.write("look_again_button", parts.today(), rules.Case(today=parts.today()))
        client, now = parts.crm.client(row["client_id"])["client"], writing.now(parts, row, account)
        return row, page("Nothing happened", checkpage.look_again(application_id, client, quiet.sentence(parts), later, questions, refusal(now, message), now), account)

    @app.get("/look-again/{application_id}", response_class=HTMLResponse)
    def look_again(application_id: str, account=Depends(checker)):
        return quiet_one(application_id, account)[1]

    @app.post("/look-again/{application_id}", response_class=HTMLResponse)
    def decide_to_look_again(application_id: str, send: str = Form(""), words: str = Form(""), account=Depends(checker)):
        if any(row["application_id"] == application_id and row["looked_on"] == parts.today().isoformat() for row in parts.database.rows("looks_again")):
            return already_done(application_id, account)
        row, _ = quiet_one(application_id, account)
        if send not in ("yes", "no"):
            return RedirectResponse(f"/look-again/{application_id}", status_code=303)
        try:
            quiet.decide(parts, row, account, send == "yes", words)
        except checking.NotPossible as problem:
            return quiet_one(application_id, account, str(problem))[1]
        return RedirectResponse("/", status_code=303)

    # Messages

    def message_and_client(message_id, account):
        row = next((row for row in parts.database.rows("messages") if row["message_id"] == message_id), None)
        if not row:
            raise NotFound(account)
        return row, parts.crm.client(application_of(row)["client_id"])["client"]

    @app.get("/messages", response_class=HTMLResponse)
    def all_messages(done: str = "", account=Depends(checker)):
        lost = checking.lost(parts)
        with_client = lambda rows: [message_and_client(row["message_id"], account) for row in rows if row["application_id"] not in lost]  # noqa: E731
        sent = [row for row in reversed(parts.database.rows("messages")) if row["message_state"] == messages.SENT]
        return page("Messages", pages.message(checkpage.DONE_ALREADY if done == "already" else "") + messagepage.body(with_client(messages.for_a_click(parts)), with_client(sent)), account, "/messages")

    @app.get("/messages/{message_id}", response_class=HTMLResponse)
    def one_message(message_id: str, account=Depends(checker)):
        row, client = message_and_client(message_id, account)
        opened[account["name"], message_id] = clock()
        return message_page(row, client, account)

    def message_page(row, client, account, message=""):
        application = application_of(row)
        now = writing.now(parts, application, account)
        may_send = row["message_state"] == messages.WAITS and messages.can_be_sent(parts, row)
        return page(messages.KINDS.get(row["kind"], "Message"), messagepage.item(row, client, may_send, now, refusal(now, message), application["stage"] == closing.CLOSED), account, "/messages")

    @app.get("/messages/{message_id}/letter")
    def letter(message_id: str, account=Depends(checker)):
        file = messages.file_of(parts, message_and_client(message_id, account)[0]["message_id"])
        if not file.exists():
            raise NotFound(account)
        return whole_file(file, files.LETTER)

    @app.post("/messages/{message_id}", response_class=HTMLResponse)
    def send_message(message_id: str, send: str = Form(""), account=Depends(checker)):
        when = opened.get((account["name"], message_id))
        if when is None or send not in ("yes", "no"):
            return RedirectResponse(f"/messages/{message_id}", status_code=303)
        try:
            if stopped := library.problems(parts.today()):
                raise checking.NotPossible(stopped[0])
            messages.decide(parts, message_id, account, send == "yes", when)
        except messages.NotWaiting:
            return RedirectResponse("/messages?done=already", status_code=303)
        except checking.NotPossible as problem:
            return message_page(*message_and_client(message_id, account), account, str(problem))
        return RedirectResponse("/messages", status_code=303)

    # Added by the AI

    def looks_at_the_ai(account=Depends(person)):
        if "P" not in access.of(account).groups:
            raise NotFound(account)
        return account

    def leads(account=Depends(person)):
        if not access.of(account).leads:
            raise NotFound(account)
        return account

    def ai_page(account, message=""):
        return page("Added by the AI", message + aipage.body(parts, access.of(account)), account, aipage.ADDRESS)

    @app.get(aipage.ADDRESS, response_class=HTMLResponse)
    def done_by_the_ai(account=Depends(looks_at_the_ai)):
        return ai_page(account)

    @app.post(f"{aipage.ADDRESS}/switch", response_class=HTMLResponse)
    def switch(job: str = Form(), put: str = Form(), reason: str = Form(""), account=Depends(leads)):
        if job not in gate.SWITCH or put not in ("On", "Off"):
            raise NotFound(account)
        try:
            gate.use_switch(parts, job, put, account["person"], reason)
        except gate.ReasonNeeded:
            return ai_page(account, pages.message("Please choose why it is switched on again. It stays off."))
        return RedirectResponse(aipage.ADDRESS, status_code=303)

    def ai_line(number, account, message=""):
        body = aipage.one_line(parts, number, access.of(account), message)
        if body is None:
            raise NotFound(account)
        return page(f"Line {number}", body, account, aipage.ADDRESS)

    @app.get(aipage.ADDRESS + "/{number}", response_class=HTMLResponse)
    def one_ai_line(number: int, account=Depends(looks_at_the_ai)):
        return ai_line(number, account)

    @app.post(aipage.ADDRESS + "/{number}", response_class=HTMLResponse)
    def second_check(number: int, result: str = Form(""), mistake: str = Form(""), account=Depends(leads)):
        try:
            second_checks.save(parts, number, result, mistake, account["person"])
        except second_checks.NotPossible as problem:
            return ai_line(number, account, pages.message(str(problem)))
        return RedirectResponse(aipage.ADDRESS, status_code=303)

    # Record

    def compliance(account=Depends(person)):
        if not access.of(account).reads_the_record:
            raise NotFound(account)
        return account

    @app.get(recordpage.ADDRESS, response_class=HTMLResponse)
    def the_record(request: Request, account=Depends(compliance)):
        return page("Record", recordpage.body(parts, dict(request.query_params)), account, recordpage.ADDRESS)

    @app.get(recordpage.OLD_ONES, response_class=HTMLResponse)
    def due_for_deletion(account=Depends(compliance)):
        return page("Due for deletion", recordpage.due_for_deletion(parts), account, recordpage.ADDRESS)

    @app.get(reservedpage.ADDRESS, response_class=HTMLResponse)
    def reserved_entries(request: Request, account=Depends(person)):
        if not access.of(account).reads_the_reserved_part:
            raise NotFound(account)
        body = reservedpage.body(parts, dict(request.query_params))
        with parts.database.change() as db:
            reserve.add(parts, db, reserve.LOOKED, account["person"])
        return page("Reserved entries", body, account, reservedpage.ADDRESS)

    @app.post(reservedpage.SEEN_ADDRESS)
    def pass_was_seen(entry: str, request: Request):
        try:
            account = person(request)
        except NobodyNamed:  # the same answer as for an address that does not exist
            raise HTTPException(status_code=404) from None
        if not access.of(account).reads_the_reserved_part or not reservedpage.seen(parts, entry, account["person"]):
            raise NotFound(account)
        return RedirectResponse(reservedpage.ADDRESS, status_code=303)

    # Tests

    @app.get("/tests", response_class=HTMLResponse)
    def tests(run: str = "", account=Depends(tester)):
        return page("Tests", testpage.body(parts.runs, run), account, "/tests")

    @app.post("/tests")
    def start_tests(what: str = Form("forms"), account=Depends(tester)):
        if what in testpage.BUTTONS:  # the one-time test starts only from the command line
            parts.runs.start(what)
        return RedirectResponse("/tests", status_code=303)

    @app.get("/tests/report.pdf")
    def report_as_a_pdf(run: str = "", account=Depends(tester)):
        found = parts.runs.load(run)
        if not found:
            raise HTTPException(404)
        return Response(reportpdf.pdf(found, parts.runs.running == run), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="Test report {run}.pdf"'})

    @app.get("/tests/copy", response_class=HTMLResponse)
    def test_copy(account=Depends(tester)):
        return page("Test copy", copypage.body(parts.copy), account, "/tests")

    @app.post("/tests/copy/fill")
    def fill_the_copy(account=Depends(tester)):
        parts.copy.fill()
        return RedirectResponse("/tests/copy", status_code=303)

    @app.post("/tests/copy/next", response_class=HTMLResponse)
    def next_day_of_the_copy(account=Depends(tester)):
        if parts.copy.exists:
            try:
                parts.copy.move_to(dates.add_working_days(parts.copy.today(), 1))
            except rules.NoRule as missing:
                return page("Test copy", copypage.body(parts.copy, pages.message(texts.no_rule(parts.today(), missing))), account, "/tests")
        return RedirectResponse("/tests/copy", status_code=303)

    @app.post("/tests/copy/date", response_class=HTMLResponse)
    def date_of_the_copy(to: str = Form(""), account=Depends(tester)):
        if parts.copy.exists:
            try:
                parts.copy.move_to(date.fromisoformat(to))
            except (ValueError, testcopy.NotLater):
                return page("Test copy", copypage.body(parts.copy, pages.message("Please choose a day after the date in the test copy.")), account, "/tests")
        return RedirectResponse("/tests/copy", status_code=303)

    return app


def whole_file(file, kind):
    return Response(files.read(file, kind), media_type=mimetypes.guess_type(file.name)[0], headers={"Content-Disposition": f"inline; filename*=utf-8''{quote(file.name)}"})


def in_a_sentence(stage):
    """"Ready to open" becomes "ready to open"."""
    return stage[0].lower() + stage[1:]


def everything(folder, records=None, admin=None):
    """The app with its real files. Its own data goes into the folder given. records: a crmlink.Crm, or None for the practice records. admin: the two of adminlink, or None for practice answers."""
    files.make_folder(folder, files.CLOCK)
    own_file = database.Database(folder / "onboarding.sqlite", fields.load())
    log.make(own_file)
    reserve.make(own_file)
    early.make(own_file)
    return Parts(own_file, records or crm.StandIn(folder / "crm-stand-in"), *(admin or (aml.StandIn(file=folder / "aml-stand-in.json"), policy.StandIn(folder / "policy-stand-in.json"))),
                 accounts.Staff(STAFF), lambda: TODAY, testruns.TestRuns(folder / "test-runs", make=everything), folder / "outbox", folder / "pictures",
                 copy=testcopy.TestCopy(folder / "test-copy", everything))


def keep_going(parts):
    """The loop, once a minute, beside the pages. A step that fails is tried again in the next round."""
    while True:
        one_round(parts)
        time.sleep(EVERY)


def one_round(parts):
    parts.ai_stopped = not model.is_there()
    try:
        steps.run_once(parts)
    except model.ModelStopped:
        parts.ai_stopped = True
    except Exception:  # the loop itself never stops
        logging.exception("Something went wrong in this round. The next one starts in a minute.")
