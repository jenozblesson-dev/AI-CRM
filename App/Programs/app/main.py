"""The web pages of the CRM. Every text from a record is made safe before it reaches the browser."""
import json
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app import access, accounts, accounts_page, added_page, answer_page, asking, attention, attention_page, by_ai_page, changes, check_page, client_page, clients_page, computed, contacts, copying, core_admin, correcting, database, fields, files, final_test, gate, home_page, incoming, intake, link, log, neighbours, new_clients_link, new_clients_page, news, note_page, notes, one_person, order_page, orders, others, owners, pages, pairs, passing, portal, portal_page, possible, reading, record_page, records, replies, reply_page, reports, rules, saves, saving, search, second, section, spreadsheet, support, support_page, suspicion, testpage, testruns, updates
from app.model import Model, ModelStopped
from app.pages import shown, table
from app.texts import say

PROJECT = Path(__file__).resolve().parent.parent
STAFF = PROJECT.parent / "Shared" / "company-staff.xlsx"
COOKIE = "crm_signed_in"  # the apps share one address, so each has a cookie name of its own
PORT = 8003  # 8000 to 8002 belong to the company assistant, the AML agent and the complaints agent

LONGEST_QUESTION, LONGEST_NOTE = 500, 2000  # letters
HITS = 6  # clients under the search bar
TEAM_LEADER = {"Customer Services team leader"}  # who runs the practice sets, checks what the AI did alone, and can switch that off
MLRO = {"Money Laundering Reporting Officer (MLRO)"}
READS_THE_RECORD = {"Head of Compliance", *MLRO}  # DPO also reads the Record page, one person at a time
PLACES = {"New clients": "/new-clients", "Please check": "/check", "Added by the AI": "/by-ai", "Record": "/record", "Tests": "/tests"}  # the menu lines that a page of the part can mark
LARGEST_FORM = 1_000_000  # characters in what a person sends to the part
NEW_BUSINESS = {"New Business adviser", "Head of New Business"}
DPO = {"Data Protection Officer"}
ADMIN = {"System administrator"}
HOME = "Home"


class SignInNeeded(Exception):
    pass


class NoClients(Exception):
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
    records: records.Records
    staff: accounts.Accounts
    staff_list: list
    folder: Path
    asker: asking.Asker
    asked: asking.Asked
    test_runs: testruns.TestRuns
    intake: intake.Intake
    saving: saving.Saving
    notes: notes.NoteReader
    support: support.Support
    attention: attention.Attention
    lines: attention.Lines
    orders: orders.Orders
    spreadsheets: spreadsheet.Made
    passing: passing.Passing
    incoming: incoming.Incoming
    replies: replies.Replies
    log: log.Log
    link: link.Link
    owners: owners.Owners
    news: news.News
    section: section.Section  # the part behind "New clients"
    new_clients: new_clients_link.NewClientsLink
    updates: updates.Updates  # what happened in the complaints agent and in the client portal
    portal: portal.Portal  # the files between the CRM and the client portal
    core_admin: core_admin.CoreAdmin  # what core admin reads before it approves or sends something
    final_test: object = None  # final_test.FinalTest, which works with all of them


def create_app(parts, clock=time.time):
    parts.records.others.neighbours[others.APPLICATIONS] = section.Applications(parts)
    parts.link.keys[link.name_of_key(link.NEW_CLIENTS)] = parts.section.crm_key  # new at each start
    staff, found = parts.staff, parts.records
    asker, asked = parts.asker, parts.asked
    sentences = {}  # {number of the question: the model's sentences}. Kept only while the app runs, and checked again at each look
    opened = {}  # {(sign-in name, paper or client): when this person opened it}, for the seconds in the list of suggestions
    told_core_admin = []  # filled at the first question of core admin since the start
    one_by_one = threading.Lock()  # two clicks on "Confirm" never save the same paper twice
    parts.saving.clock = parts.incoming.clock = clock
    signed_in = {}  # {secret in the browser's cookie: [sign-in name, time of the last activity]}
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=pages.STATIC))

    @app.middleware("http")
    async def only_our_own_files(request, call_next):
        answer = await call_next(request)
        answer.headers["Content-Security-Policy"] = pages.ONLY_OURS.replace("frame-ancestors 'none'", "frame-ancestors 'self'") if request.url.path.endswith("/file") or request.url.path.startswith("/papers/") else pages.ONLY_OURS
        answer.headers["X-Content-Type-Options"] = "nosniff"
        if not request.url.path.startswith("/static"):
            answer.headers["Cache-Control"] = "no-store"  # so that nobody sees a client with the Back button after signing out
        return answer

    def page(title, body, account=None, tab="/", client="", heading=True, style=""):
        tabs = [("/", "Home")] + ([("/clients", "Clients")] if account and "A" in access.of(account).groups else [])
        tabs += [("/new-clients", "New clients")] if account and access.of(account).possible != "nothing" else []
        tabs += [("/by-ai", "Added by the AI")] if account and account["job"] in {job for pair in rules.value("second_check_by").values() for job in pair} else []
        tabs += [("/spreadsheets", "Spreadsheets")] if account and account["job"] in READS_THE_RECORD else []
        tabs += [("/one-person", "One person's data")] if account and account["job"] in DPO else []
        tabs += [("/record", "Record")] if account and account["job"] in READS_THE_RECORD | DPO else []
        tabs += [("/accounts", "Accounts")] if account and account["job"] in ADMIN else []
        tabs += [("/reports", "Reports"), ("/tests", "Tests")] if account and account["job"] in TEAM_LEADER else []
        if account and access.of(account).adds_papers:
            tabs[2:2] = [("/tasks", "Tasks"), ("/check", "Please check", len(to_check(account)) + len(for_the_leader(account)) + len(support_to_confirm(account)) + len(prepared_for(account)) + len(portal_changes_for(account))), ("/added", "Added papers")]
        waiting = alerts_for(account) if account else ()
        return pages.page(title, body, account, [(*one, 0)[:3] for one in tabs] if account else (), tab, answer_page.box(client, "A" in access.of(account).groups) if account else "",
                          added_page.box(client, account["job"] in NEW_BUSINESS) + news.link(sum(one["new"] for one in parts.news.lines(account)), tab == "/news") if account and access.of(account).adds_papers else "", (note_page.alert if title == HOME else note_page.short_alert)(waiting), heading, style)

    def prepared_for(account):
        """New details from emails of possible clients, for New Business."""
        return parts.new_clients.prepared(waiting=True) if account["job"] in NEW_BUSINESS else []

    def note_down(account, what, client_id=None, details="", old=None, new=None, groups=""):
        parts.log.add(account, what, client_id, details, rules.stamp(clock()), None, old, new, groups)

    def alerts():
        return parts.saving.contacts.alerts(parts.intake.all())

    def alerts_for(account):
        """The team leader sees all of them. Client Care sees a message of the portal that names them."""
        if account["job"] in TEAM_LEADER:
            return alerts()
        return [one for one in alerts() if account["person"] in one["reading"]["note"].get("alert", ())] if access.of(account).adds_papers else []

    def portal_changes_for(account):
        return parts.portal.changes() if access.of(account).adds_papers and account["job"] not in NEW_BUSINESS else []

    def person(request: Request):
        """The person behind the cookie. A closed account, or a new job, counts at once."""
        key = request.cookies.get(COOKIE)
        name, last = signed_in.get(key, (None, 0))
        account = staff.get(name) if name and clock() - last <= rules.value("signed_out_minutes") * 60 else None
        if not account:
            signed_in.pop(key, None)
            raise SignInNeeded
        signed_in[key] = [name, clock()]
        return account

    def reader(account=Depends(person)):
        """A person who may see client records."""
        if "A" not in access.of(account).groups:
            raise NoClients(account)
        return account

    def adder(account=Depends(person)):
        if not access.of(account).adds_papers:
            raise NotFound(account)
        return account

    def new_business(account=Depends(person)):
        if account["job"] not in NEW_BUSINESS:
            raise NotFound(account)
        return account

    def team_leader(account=Depends(person)):
        if account["job"] not in TEAM_LEADER:
            raise NotFound(account)
        return account

    @app.exception_handler(SignInNeeded)
    def sign_in_needed(request, error):
        return RedirectResponse("/sign-in" if staff.are_set_up() else "/set-up", status_code=303)

    @app.exception_handler(NoClients)
    def no_clients(request, error):
        return HTMLResponse(page("Clients", f"<p>{say('no_client_access')}</p>\n", error.account), status_code=403)

    @app.exception_handler(NotFound)
    def not_found(request, error):
        note_down(error.account, "Refused", details=f"{'Tried to change something' if request.method == 'POST' else 'Tried to open a page'}: {request.url.path}")
        return HTMLResponse(page("Not found", f"<p>{escape(say("nothing_found"))}</p>\n", error.account), status_code=404)

    @app.exception_handler(suspicion.Suspicion)
    def not_written_here(request, error):
        """Nothing was saved, and the words are not shown again."""
        return HTMLResponse(page("Do not write this here", note_page.suspicion(), person(request)), status_code=422)

    @app.exception_handler(rules.NoRule)
    def rules_need_checking(request, error):
        return HTMLResponse(page("Rules need checking", f"<p>{escape(say('rules_need_checking', rule=error.rule, date=pages.day(error.day)))}</p>\n"), status_code=503)

    # Signing in

    @app.get("/set-up", response_class=HTMLResponse)
    def set_up_page():
        if staff.are_set_up():
            return RedirectResponse("/sign-in", status_code=303)
        return page("Set up the accounts", """<div class="small"><p>This creates a password for each made-up person. The passwords are shown
once, on the next page. Have your password manager or a sheet of paper ready.</p>
<form method="post" action="/set-up"><button>Create the passwords</button></form></div>""")

    @app.post("/set-up", response_class=HTMLResponse)
    def set_up():
        try:
            passwords = staff.set_up(parts.staff_list)
        except accounts.AlreadySetUp:
            return RedirectResponse("/sign-in", status_code=303)
        jobs = {row[0]: row[2] for row in parts.staff_list}
        rows = [[escape(name), escape(jobs[name]), f"<code>{password}</code>"] for name, password in passwords.items()]
        return page("The passwords", """<p><strong>This page cannot be opened again.</strong> Copy the passwords to a safe place now, not into a
file in the project folder. The app keeps only a scrambled form of them.</p>
""" + table(["Sign-in name", "Job", "Password"], rows) + '<p><a href="/sign-in">Go to Sign in</a></p>')

    @app.get("/sign-in", response_class=HTMLResponse)
    def sign_in_page():
        return pages.sign_in() if staff.are_set_up() else RedirectResponse("/set-up", status_code=303)

    @app.post("/sign-in", response_class=HTMLResponse)
    def sign_in(name: str = Form(""), password: str = Form("")):
        account = staff.sign_in(name.strip(), password)
        if not account:
            return pages.sign_in(say("sign_in_refused"))
        key = secrets.token_urlsafe(32)
        signed_in[key] = [account["name"], clock()]
        answer = RedirectResponse("/", status_code=303)
        answer.set_cookie(COOKIE, key, httponly=True, samesite="strict")
        return answer

    @app.post("/sign-out")
    def sign_out(request: Request):
        signed_in.pop(request.cookies.get(COOKIE), None)
        return RedirectResponse("/sign-in", status_code=303)

    # Ask

    @app.post("/ask", response_class=HTMLResponse)
    def ask(question: str = Form(""), client: str = Form(""), about: str = Form("", alias="page"), account=Depends(person)):
        question = " ".join(question.split())[:LONGEST_QUESTION]
        if not question:
            return RedirectResponse("/", status_code=303)
        if suspicion.told_to_the_ask_box(question):
            raise suspicion.Suspicion
        if "A" in access.of(account).groups and not client and (named := found.named(access.of(account), question)):
            return RedirectResponse(f"/clients/{named}", status_code=303)
        client_id, open_page = (one if "A" in access.of(account).groups and one and found.find("clients", access.of(account), client_id=one) else None for one in (client, about))
        if not client_id and (kind := orders.kind(question)):
            return follow_order(kind, question, open_page, account)
        start = time.monotonic()
        try:
            _, read = asker.read(question, account, client_id, open_page, asked.last(account["name"]))
        except ModelStopped:
            return page("Answer", answer_page.question(question) + f"<p>{say('ai_not_running')}</p>\n", account)
        refused = asker.refused(read, account)
        read |= {} if refused and not refused.reading else {"waits": True}
        now = datetime.fromtimestamp(clock()).isoformat(timespec="seconds")
        number = asked.add(account["name"], now, question, read, round(time.monotonic() - start, 1))
        note_down(account, "Asked a question", read.get("client"), question, groups=groups_of_question(question, read))
        if refused and not read.get("waits"):
            note_no_spreadsheet(question, read, refused, account)
        return RedirectResponse(f"/answers/{number}", status_code=303)

    def note_no_spreadsheet(question, read, answer, account):
        if read.get("spreadsheet") and not answer.result:
            parts.spreadsheets.add(account, datetime.fromtimestamp(clock()).isoformat(timespec="seconds"), question, asking.uses_aml(read), 0, "Nothing found" if answer.text in (say("nothing_found"), say("no_record_fits")) else "Refused")

    @app.post("/answers/{number}/search", response_class=HTMLResponse)
    async def search_now(number: int, request: Request, account=Depends(person)):
        """The person saw how the question was read, and presses "Search". Without a change the AI model words the answer. A reading that the person changed is searched by code alone."""
        entry = asked.get(number, account["name"])
        if not entry:
            raise NotFound(account)
        sent = {key: str(value)[:LONGEST_QUESTION] for key, value in (await request.form()).items()}
        return await run_in_threadpool(search_after_reading, entry, sent, account)

    def search_after_reading(entry, sent, account):
        number, read = entry["id"], {key: one for key, one in entry["plan"].items() if key != "waits"}
        there = RedirectResponse(f"/answers/{number}", status_code=303)
        if len(read) == len(entry["plan"]) or (refused := asker.refused(read, account)) and not refused.reading:  # already searched, or no longer open to this person
            return there
        changed = []
        if read["source"] != "documents" and sent:
            try:
                read = correcting.corrected(read, sent, found, access.of(account))
            except correcting.NotPossible:
                raise NotFound(account)
            except search.BadPlan as problem:
                return page("Answer", answer_page.question(entry["question"]) + pages.message(str(problem)) + correct_form(entry, account), account)
            changed = correcting.differences(entry["plan"], read)
        if not changed:
            if entry["plan"]["source"] == "build":  # what is left of the AI's reading does not cover the question, so its rows would look like an answer
                return there
            read = {key: one for key, one in entry["plan"].items() if key != "waits"}
        start, question = time.monotonic(), read.get("asked_as") or entry["question"]
        if changed and asker.rule_left_out(question, entry["plan"], read, account):
            read["rule_left_out"] = True
        try:
            read, answer = (read, asker.find(read, account)) if changed else asker.answer(spreadsheet.asked_for(question) or question, read, account, sentences_can_wait=True)
        except ModelStopped:
            return page("Answer", answer_page.question(entry["question"]) + f"<p>{say('ai_not_running')}</p>\n", account)
        if not asked.searched(number, read, round(time.monotonic() - start, 1)):
            return there
        note_changes(entry, read, changed, account)
        note_no_spreadsheet(entry["question"], read, answer, account)
        if answer.result and not changed:
            sentences[number] = answer.text
        return there

    def groups_of_question(question, read):
        """What a reader of the record needs to see this question. The words of a question can tell something about its answer."""
        if asking.uses_aml(read) or asking.about_aml(question):
            return log.AML
        kinds = found.fields.paper_groups
        words = f"{question} {[one['value'] for one in (read.get('raw') or {}).get('filters', [])]}".lower()
        strict = "F" if "source of wealth" in words or any(kind.lower() in words for kind in kinds["F"] if kind != "Application form") else ""
        return ("E" if read.get("part") == found.fields.parts["papers"].name else "") + strict

    @app.get("/answers/{number}", response_class=HTMLResponse)
    def earlier_answer(number: int, page_number: int = Query(1, alias="page"), account=Depends(person)):
        """Searches again with the access that the person has now. So a change of job counts at once."""
        entry = asked.get(number, account["name"])
        if not entry:
            raise NotFound(account)
        read = entry["plan"]
        if read.get("waits"):
            refused = asker.refused(read, account)
            if not refused:
                return page("Answer", answer_page.before_search(entry, asker.reading(read, account), correct_form(entry, account) if read["source"] == "records" else answer_page.search_button(number)), account)
            return page("Answer", answer_page.body(entry, refused, page_number, correct_form(entry, account)), account)
        try:
            answer = asker.find(read, account)
        except ModelStopped:
            return page("Answer", answer_page.question(entry["question"]) + f"<p>{say('ai_not_running')}</p>\n", account)
        said = sentences.pop(number, "") if asking.uses_aml(entry["plan"]) else sentences.get(number, "")  # AML information is shown once, and kept nowhere
        if answer.result and asker.still_fits(said, answer):
            answer.text = said
        return page("Answer", answer_page.body(entry, answer, page_number, correct_form(entry, account)), account)

    @app.post("/answers/{number}/spreadsheet")
    def as_spreadsheet(number: int, account=Depends(person)):
        """Searches again with the access of now, and gives the rows as a file. The CRM keeps no copy."""
        entry = asked.get(number, account["name"])
        answer = asker.find({key: one for key, one in entry["plan"].items() if key != "rule"}, account) if entry and entry["plan"]["source"] == "records" and not entry["plan"].get("waits") else None
        if not answer or not answer.result:
            raise NotFound(account)
        now = datetime.fromtimestamp(clock()).isoformat(timespec="seconds")
        parts.spreadsheets.add(account, now, entry["question"], asking.uses_aml(entry["plan"]), len(answer.result.rows), "Made")
        note_down(account, "Made a spreadsheet", entry["plan"].get("client"), f"{len(answer.result.rows)} rows. {entry['question']}", groups=groups_of_question(entry["question"], entry["plan"]))
        facts = [("Asked by", f"{account['person']}, {account['job']}"), ("Made on", pages.day(now)), ("Question", entry["question"]), *(("Left out", one) for one in answer.left_out)]
        return Response(spreadsheet.file(answer.results(), facts), media_type=spreadsheet.TYPE, headers={"Content-Disposition": f'attachment; filename="answer-{number}.xlsx"'})

    @app.get("/spreadsheets", response_class=HTMLResponse)
    def spreadsheets(account=Depends(person)):
        if account["job"] not in READS_THE_RECORD:
            raise NotFound(account)
        return page("Spreadsheets", answer_page.spreadsheets(parts.spreadsheets.all(account["job"] in MLRO)), account, "/spreadsheets")

    def correct_form(entry, account):
        """Only for a question about the client records that this person may see. Before the search it has the button "Search"."""
        read, may = entry["plan"], access.of(account)
        if read["source"] not in ("records", "build") or not read["raw"] or not found.visible(next(part.key for part in found.fields.everything().values() if part.name == read["part"]), may):
            return ""
        return correcting.form(entry["id"], read, found, may, read["client"] and client_names().get(read["client"]), not read.get("waits"), read["source"] == "build")

    @app.post("/answers/{number}/correct", response_class=HTMLResponse)
    async def correct(number: int, request: Request, account=Depends(person)):
        """Searches again with the reading as the person changed it. Each part that was changed is one line in the list of suggestions."""
        entry, may = asked.get(number, account["name"]), access.of(account)
        if not entry or entry["plan"].get("waits") or not correct_form(entry, account):
            raise NotFound(account)
        sent = {key: str(value)[:LONGEST_QUESTION] for key, value in (await request.form()).items()}
        try:
            read = correcting.corrected(entry["plan"], sent, found, may)
        except correcting.NotPossible:
            raise NotFound(account)
        except search.BadPlan as problem:
            return page("Answer", answer_page.question(entry["question"]) + pages.message(str(problem)) + correct_form(entry, account), account)
        changed = correcting.differences(entry["plan"], read)
        if not changed:
            return RedirectResponse(f"/answers/{number}", status_code=303)
        note_changes(entry, read, changed, account)
        new = asked.add(account["name"], datetime.fromtimestamp(clock()).isoformat(timespec="seconds"), entry["question"], read, None)
        return RedirectResponse(f"/answers/{new}", status_code=303)

    def note_changes(entry, read, changed, account):
        """Each part of the reading that a person changed is one line in the list of suggestions."""
        if not changed:
            return
        hidden = asking.uses_aml(entry["plan"]) or asking.uses_aml(read)
        if hidden:  # the team leader reads the list of suggestions, and may not see AML information
            changed = [("What is searched", "Hidden", "Hidden")]
        with parts.database.change() as db:
            db.execute("BEGIN IMMEDIATE")
            parts.saving.add_suggestions(db, None if hidden else entry["plan"]["client"], say("hidden_aml_question") if hidden else f"The question: {entry['question']}", [(detail, before, "", "Changed", after) for detail, before, after in changed], account, None, job=gate.PAPERS_AND_NOTES)

    # Orders in the Ask box

    def follow_order(kind, text, open_page, account):
        """An order follows the levels of section 8. What the CRM never does is refused without the AI model."""
        def answer(words):
            return page("Your order", answer_page.question(text) + f"<p>{escape(words)}</p>\n", account)
        suspicion.keep_out(text)
        may = access.of(account)
        if "A" not in may.groups:
            return answer(say("no_client_access"))
        if kind == orders.MONEY:
            return answer(parts.orders.money(text) if "D" in may.groups else say("no_money"))
        if kind in (orders.DELETE, orders.OTHER):
            return answer(say("no_delete" if kind == orders.DELETE else "no_such_order"))
        if not may.adds_papers:
            return answer(say("order_not_open"))
        if kind == orders.A_NOTE:
            return write_a_note(text, open_page or "", account)
        fingerprint, start = parts.intake.note_print(text, open_page, rules.TODAY.isoformat()), time.monotonic()
        if parts.intake.has(fingerprint):
            return answer(say("same_note"))
        try:
            with asker.model.a_person_waits():
                if kind == orders.TASK and parts.orders.for_several(text):
                    return order_for_several(text, account, answer)
                reading = parts.orders.change(text, open_page) if kind == orders.CHANGE else parts.orders.task(text, open_page, account)
        except ModelStopped:
            return answer(say("ai_not_running"))
        return keep_typed(reading, fingerprint, start, account)

    def keep_typed(reading, fingerprint, start, account):
        try:
            number = parts.intake.keep_typed(reading, fingerprint, start, account, rules.stamp(clock()))
        except intake.AlreadyAdded as problem:
            return page("The note was not saved again", pages.message(str(problem)), account)
        return RedirectResponse(f"/added/{number}", status_code=303)

    def order_for_several(text, account, answer):
        """Finds the clients like the answer to a question. Nothing is saved before the person confirms the list."""
        group = parts.orders.group(text)
        if not group:
            return answer(say("not_understood"))
        question, what, due = group
        read = asker.understand(question, account)
        if read["source"] == "build":  # there is no page here to build the search on
            return answer(say("not_understood"))
        listed = asker.find(read, account)
        clients = list(dict.fromkeys(row["client_id"] for row in listed.result.rows if row.get("client_id"))) if listed.result else []
        if not clients:
            return answer(listed.text)
        return RedirectResponse(f"/orders/{parts.orders.keep(account['name'], text, what, due, clients, listed.result.reading)}", status_code=303)

    def order_of(number: int, account=Depends(adder)):
        order = parts.orders.get(number, account["name"])
        if not order:
            raise NotFound(account)
        if order["state"] != "Waits":
            raise saving.AlreadyDone
        return order

    @app.get("/orders/{number}", response_class=HTMLResponse)
    def one_order(order=Depends(order_of), account=Depends(adder)):
        opened.setdefault((account["name"], f"order {order['id']}"), clock())
        return page("Your order", order_page.body(order, client_names(), order["clients"], order["what"], order["due"]), account)

    @app.post("/orders/{number}", response_class=HTMLResponse)
    async def decide_order(request: Request, order=Depends(order_of), account=Depends(adder)):
        sent = await request.form()
        chosen, what, due = [str(one) for one in sent.getlist("chosen")] if sent.get("do") == "confirm" else [], " ".join(str(sent.get("what", "")).split()), str(sent.get("due", ""))
        suspicion.keep_out(what)
        if sent.get("do") == "confirm" and (not chosen or orders.task_problem(what, due)):
            return page("Your order", order_page.body(order, client_names(), chosen, what, due, say("task_incomplete") if chosen else say("choose_client")), account)
        parts.orders.close(order, chosen, what, second.as_date(due), account, seconds_so_far(account, f"order {order['id']}"), rules.stamp(clock()))
        return RedirectResponse("/tasks" if chosen else "/", status_code=303)

    @app.get("/records/{part}/{number}", response_class=HTMLResponse)
    def one_record(part: str, number: str, account=Depends(reader)):
        """One contact, withdrawal or other record. The link of a client and of a paper goes to its own page."""
        listed = found.fields.parts.get(part)
        try:
            rows = found.find(part, access.of(account), **{next(iter(listed.fields)): number}) if listed else []
        except records.Hidden:
            rows = []
        if not rows:
            raise NotFound(account)
        return page(f"{listed.name} {number}", answer_page.record(listed, computed.add(part, rows[0])) + (reply_page.button(number) if part == "contacts" and may_reply(rows[0], account) else ""), account)

    # Papers

    def possible_clients():
        with parts.database.change() as db:
            return possible.numbers(db)

    def may_open(item, account):
        """Once the type is sure, the group of the paper decides. Until then only the person who added it and New Business can open it."""
        if not item:
            return False
        groups, read = access.of(account).groups, item["reading"]
        if item["who"] == intake.INCOMING and item["state"] == intake.FAILED and not item["file"]:  # it was refused, and somebody has to know
            return True
        if item["file"] and access.of(account).possible != "all" and (item["client_id"] or ((read or {}).get("client") or {}).get("client")) in possible_clients():
            return parts.records.reads_danger(access.of(account), item["id"])
        if item["client_id"]:
            return found.fields.paper_group(read["type"]) in groups
        sure = item["state"] == saving.CHECK and read["type"] == read["type_by_rule"] and not read.get("only_the_rule") and found.fields.paper_group(read["type"]) in groups
        return sure or item["who"] == account["name"] or "F" in groups

    def may_decide(item, account):
        """Everybody who adds papers, or only the team that decided_by names."""
        team = decided_by(item)
        return team is None or (support.decides(account) if team == "Client Care" else "F" in access.of(account).groups)

    def decided_by(item):
        """A paper that may belong to group F is decided by New Business, because only they may see all of it. A permission to speak is decided by Client Care."""
        kinds = {item["reading"]["type"], item["reading"]["type_by_rule"]} - {None, "Something else"}
        if any(found.fields.paper_group(kind) == "F" for kind in kinds):
            return "New Business"
        return "Client Care" if kinds & set(saving.PERMISSIONS) else None

    def to_check(account):
        """The newest first, and above them what sounds like a complaint."""
        def place(item):
            return not (passing.unhappy(item) or passing.asks(item)), not waits_for_the_writer(item)
        return sorted((item for item in parts.intake.all() if item["state"] == saving.CHECK and may_open(item, account) and (not waits_for_the_writer(item) or shows_it_to(item, account))), key=place)

    def waits_for_the_writer(item):
        return saving.made_from_words(item["reading"] or {}) and not item["reading"].get("is_picture")

    def shows_it_to(item, account):
        """A note or an email waits for the person who added it, and an email from the folder for Customer Services. The team leader sees it too from the end of the next working day, and a sign of a complaint at once, because it is answered the same day."""
        if item["file"] and ((item["reading"] or {}).get("client") or {}).get("client") in possible_clients():
            return account["job"] in NEW_BUSINESS  # one way for the emails of a possible client, so that nobody gets two answers
        if item["who"] == account["name"] or item["who"] == intake.INCOMING and "Customer Services" in account["job"]:
            return True
        if account["job"] not in TEAM_LEADER:
            return support.decides(account) and item["reading"]["type"] in saving.PERMISSIONS
        try:
            return passing.asks(item) or passing.unhappy(item) or rules.TODAY > rules.add_working_days(date.fromisoformat(item["added_at"][:10]), 1)
        except rules.NoHolidays:
            return True

    def for_the_leader(account):
        """The second changes of contact details that this person confirms: the team leader, or for a possible client the Head of New Business."""
        changes = parts.saving.changes
        return [row | {"held": changes.held(row["client_id"], row["person_id"])} for row in changes.waiting() if changes.confirmer(row["client_id"]) == account["job"]]

    def support_to_confirm(account):
        return parts.support.waiting() if support.decides(account) else []

    def added_item(number: int, account=Depends(adder)):
        item = parts.intake.get(number)
        if not may_open(item, account):
            raise NotFound(account)
        return item

    def item_to_decide(item=Depends(added_item), account=Depends(adder)):
        if not item["reading"] or not may_decide(item, account):
            raise NotFound(account)
        return item

    @app.exception_handler(saving.AlreadyDone)
    def already_done(request, error):
        return HTMLResponse(page("Already done", f'<p>{say('already_done')}</p>\n<p><a href="/">Go to Home</a></p>\n', person(request)), status_code=409)

    @app.exception_handler(saving.ForClientCare)
    def for_client_care(request, error):
        return HTMLResponse(page("Passed to Client Care", f"<p>{escape(say('client_care_only'))}</p>\n", person(request)))

    def seconds_so_far(account, what):
        start = opened.get((account["name"], what))
        return round(clock() - start) if start is not None else None

    @app.post("/add", response_class=HTMLResponse)
    def add(file: UploadFile = File(), original: str = Form(""), account=Depends(adder)):
        if original not in ("Yes", "No") and files.kind_of(file.filename or "") != ".eml":
            return page("The file was not added", pages.message(say("original_needed")), account, "/added")
        try:
            number = parts.intake.add(file.filename or "", file.file.read(files.largest() + 1), account["name"], rules.stamp(clock()), pages.day, original)
        except files.NotReadable as problem:
            return page("The file was not added", pages.message(str(problem)), account, "/added")
        return RedirectResponse(f"/added/{number}", status_code=303)

    @app.get("/added", response_class=HTMLResponse)
    def added(account=Depends(adder)):
        return page("Added papers", added_page.listed([item for item in parts.intake.all() if may_open(item, account) or item["who"] == account["name"]]), account, "/added")

    @app.get("/check", response_class=HTMLResponse)
    def please_check(account=Depends(adder)):
        prepared = prepared_for(account)
        for one in prepared:
            opened.setdefault((account["name"], f"prepared {one['id']}"), clock())
        return page("Please check", (new_clients_page.views("/check", account["job"]) if account["job"] in NEW_BUSINESS else "") + check_page.listed(to_check(account), new_clients_page.prepared(prepared, client_names(), found.fields) + portal_page.changes(portal_changes_for(account), client_names()) + check_page.waiting_for_the_leader(for_the_leader(account), True, client_names()) + support_page.to_confirm(support_to_confirm(account), client_names())), account, "/check")

    # Notes, contacts and tasks

    def client_of(client_id, account):
        """The client number that a person typed or whose page was open."""
        client_id = client_id.strip().upper()
        return client_id if parts.saving.is_client(client_id) else None

    @app.post("/notes", response_class=HTMLResponse)
    def write_a_note(text: str = Form(""), client: str = Form(""), account=Depends(adder)):
        return save_a_note(text, client, account)

    def save_a_note(text, client, account, meeting=None):
        text, open_page = text.strip()[:LONGEST_NOTE], client_of(client, account)
        suspicion.keep_out(text)
        if not text:
            return RedirectResponse("/", status_code=303)
        try:
            number = parts.intake.typed_note(parts.notes, text, open_page, account, rules.stamp(clock()), meeting)
        except intake.AlreadyAdded as problem:
            return page("The note was not saved again", pages.message(str(problem)), account)
        except ModelStopped:
            return page("Write the entry by hand", note_page.by_hand({"client": open_page or "", "what_was_said": text} | ({"how": notes.MEETING, "date": pages.day(meeting)} if meeting else {}), found.fields, say("ai_stopped_for_notes"), text), account)
        return RedirectResponse(f"/added/{number}", status_code=303)

    @app.get("/notes/new", response_class=HTMLResponse)
    def note_form(client: str = "", account=Depends(adder)):
        return page("New note", note_page.box(client_of(client, account) or ""), account, "")

    @app.get("/meetings/new", response_class=HTMLResponse)
    def meeting_form(client: str = "", account=Depends(adder)):
        return page("New meeting", note_page.meeting_box(client_of(client, account) or ""), account, "")

    @app.post("/meetings", response_class=HTMLResponse)
    def write_a_meeting(text: str = Form(""), client: str = Form(""), day: str = Form(""), account=Depends(adder)):
        """Goes the way of a note. Only the code says that it was a meeting, and on which day."""
        held = second.as_date(day)
        if not text.strip() or not held or held > rules.TODAY.isoformat():
            suspicion.keep_out(text)
            return page("New meeting", note_page.meeting_box(client_of(client, account) or "", {"text": text[:LONGEST_NOTE], "day": day}, say("meeting_incomplete")), account, "")
        return save_a_note(text, client, account, held)

    @app.get("/news", response_class=HTMLResponse)
    def what_is_new(account=Depends(adder)):
        lines = parts.news.lines(account)
        parts.news.looked(account)
        return page("News", news.body(lines, client_names()), account, "/news")

    @app.get("/reports", response_class=HTMLResponse)
    def all_reports(account=Depends(team_leader)):
        may = access.of(account)
        clients = {row["client_id"]: (row["client_name"], row["looked_after_by"]) for row in found.find("clients", may)}
        return page("Reports", reports.body(reports.figures(found, parts.attention, may), clients), account, "/reports")

    @app.get("/tasks/new", response_class=HTMLResponse)
    def task_form(client: str = "", account=Depends(adder)):
        return page("New task", note_page.task_form(client_of(client, account) or ""), account, "/tasks")

    @app.get("/contacts/new", response_class=HTMLResponse)
    def contact_form(client: str = "", account=Depends(adder)):
        return page("Write the entry by hand", note_page.by_hand({"client": client_of(client, account) or ""}, found.fields), account)

    @app.post("/contacts", response_class=HTMLResponse)
    async def contact_by_hand(request: Request, account=Depends(adder)):
        sent = {key: "" for key in ("client", "date", "how", "direction", "reason", "what_was_said", "for_client", "task", "due")} | {key: str(value)[:LONGEST_NOTE] for key, value in (await request.form()).items()}
        suspicion.keep_out(sent["what_was_said"], sent["for_client"], sent["task"])
        client_id = client_of(sent["client"], account)
        problem = parts.saving.contacts.by_hand(client_id, sent, account, rules.stamp(clock())) if client_id else say("choose_client")
        if problem:
            return page("Write the entry by hand", note_page.by_hand(sent, found.fields, problem), account)
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    def of_new_clients(account, most=None):
        """What waits for New Business in the section. It has no button "Done", because only the decision itself ends it."""
        if account["job"] not in NEW_BUSINESS:
            return ""
        return new_clients_page.waiting(parts.section.tasks(account["name"]), most)

    def tasks_view(account, problem="", view=""):
        """Mine, everyone's, and the late ones. Only the owner and the team leader can change a task."""
        people = [row[1] for row in parts.staff_list if access.of({"job": row[2]}).adds_papers]
        control, everyone = parts.saving.contacts, sorted((row for row in found.find("tasks", access.of(account)) if row["status"] == contacts.OPEN), key=lambda row: (row["due"] or "", row["task_id"]))
        views = {"mine": [row for row in everyone if control.owns(row, account)], "all": everyone, "late": [row for row in everyone if row["due"] and row["due"] < rules.TODAY.isoformat()]}
        view = view if view in views else "all" if account["job"] in TEAM_LEADER else "mine"
        return page("Tasks", (of_new_clients(account) if view == "mine" else "") + note_page.tasks(views[view], {row["task_id"] for row in views[view] if control.may_change(row, account)}, client_names(), people, view, {key: len(rows) for key, rows in views.items()}, problem), account, "/tasks")

    @app.get("/tasks", response_class=HTMLResponse)
    def tasks(view: str = "", account=Depends(adder)):
        return tasks_view(account, view=view)

    @app.post("/tasks", response_class=HTMLResponse)
    def new_task(client: str = Form(""), what: str = Form(""), due: str = Form(""), back: str = Form(""), account=Depends(adder)):
        suspicion.keep_out(what)
        client_id = client_of(client, account)
        problem = parts.saving.contacts.task_by_hand(client_id, what, due, account, rules.stamp(clock())) if client_id else say("choose_client")
        return tasks_view(account, problem) if problem else back_to(back, account)

    @app.post("/tasks/{number}", response_class=HTMLResponse)
    def change_a_task(number: str, do: str = Form(), due: str = Form(""), owner: str = Form(""), back: str = Form(""), account=Depends(adder)):
        control = parts.saving.contacts
        task = control.find_task(number)
        if not task or not control.may_change(task, account):
            raise NotFound(account)
        if task["status"] != contacts.OPEN:
            raise saving.AlreadyDone
        if do == "done":
            new = {"status": contacts.DONE}
        elif do == "move":
            if not (day := second.as_date(due)):
                return tasks_view(account, say("no_real_date", detail="Due", value=due))
            new = {"due": day}
        elif do == "give" and owner in {row[1] for row in parts.staff_list if access.of({"job": row[2]}).adds_papers}:
            new = {"owner": owner}
        else:
            raise NotFound(account)
        control.change_task(task, account, rules.stamp(clock()), **new)
        return back_to(back, account)

    def back_to(client, account):
        """From the page of a client the person stays there."""
        return RedirectResponse(f"/clients/{client_id}" if (client_id := client_of(client, account)) else "/tasks", status_code=303)

    @app.post("/alerts/{number}")
    def alert_was_read(number: int, account=Depends(person)):
        item = parts.intake.get(number)
        if not item or account["job"] not in TEAM_LEADER and number not in [one["id"] for one in alerts_for(account)]:
            raise NotFound(account)
        parts.saving.contacts.seen(item, account, rules.stamp(clock()))
        return RedirectResponse(f"/added/{number}", status_code=303)

    def hints(item):
        """What the person should see at once about a note or an email."""
        note = (item["reading"] or {}).get("note")
        if not note or item["state"] == saving.UNDONE:
            return ""
        waits = item["state"] == saving.CHECK
        client_id = (item["reading"]["client"] or {}).get("client") if waits else item["client_id"]
        count, first = parts.saving.contacts.same_before(client_id, note["reason"]) if client_id and note["direction"] == "From client" else (0, None)
        count += bool(waits and count)  # this one has no reason yet
        return note_page.hints(note, client_id, count, first, bool(note.get("text")) and new_detail(note["text"], client_id), item["id"] if passing.unhappy(item) else None, parts.passing.day_of(item))

    def new_detail(text, client_id):
        """True when a note has a phone number or email address that is not the one in our record."""
        client = next((row for row in parts.database.rows("clients") if row["client_id"] == client_id), None)
        said = [re.sub(r"\D", "", one) for one in re.findall(r"\b0[\d ]{9,13}\d\b", text)] + [one.lower() for one in re.findall(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", text, re.I)]
        ours = {re.sub(r"\D", "", client["phone"] or ""), (client["email"] or "").lower()} if client else set()
        return bool(client) and any(one not in ours for one in said)

    def client_names():
        return {row["client_id"]: row["client_name"] for row in parts.database.rows("clients")}

    @app.post("/prepared/{number}", response_class=HTMLResponse)
    def decide_prepared(number: int, do: str = Form(), new: str = Form(""), way: str = Form(""), account=Depends(new_business)):
        now, start = rules.stamp(clock()), opened.get((account["name"], f"prepared {number}"))
        try:
            problem = parts.new_clients.decide(number, account, new if do == "confirm" else None, way, now, start and rules.stamp(start))
        except (new_clients_link.Refused, new_clients_link.NotFound):
            problem = say("prepared_is_old")
        return page("Not changed", pages.message(problem) + '<p><a href="/check">Back to the list</a></p>', account, "/check") if problem else RedirectResponse("/check", status_code=303)

    @app.post("/portal-changes/{number}", response_class=HTMLResponse)
    def decide_a_portal_change(number: int, do: str = Form(), way: str = Form(""), account=Depends(adder)):
        if account["job"] in NEW_BUSINESS:
            raise NotFound(account)
        try:
            problem = parts.portal.decide(number, account, do, way)
        except portal.NotFound:
            raise NotFound(account) from None
        return page("Not changed", pages.message(problem) + '<p><a href="/check">Back to the list</a></p>', account, "/check") if problem else RedirectResponse("/check", status_code=303)

    @app.post("/clients/{client_id}/portal-paper")
    def ask_for_a_paper(client_id: str, kind: str = Form(), account=Depends(adder)):
        if not client_of(client_id, account) or client_id in possible_clients():
            raise NotFound(account)
        try:
            parts.portal.ask_for(client_id, kind, account)
        except portal.NotFound:
            raise NotFound(account) from None
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    @app.get("/wishes/{number}")
    def wishes_form(number: int, account=Depends(reader)):
        try:
            one, data = parts.portal.wishes_form(number)
        except portal.NotFound:
            raise NotFound(account) from None
        if account["job"] not in portal.SEES_WISHES:
            raise NotFound(account)
        note_down(account, "Opened a wishes form", one["client_id"], one["file"])
        return Response(data, media_type="application/pdf")

    def of_the_portal(client_id, account):
        """The box on the page of a client. A possible client has no portal yet."""
        if "B" not in access.of(account).groups or client_id in possible_clients():
            return ""
        people, papers = [[row for row in parts.database.rows(part) if row["client_id"] == client_id] for part in ("people", "papers")]
        needed = parts.portal.papers_needed(client_id, people, papers) if "E" in access.of(account).groups else []
        return portal_page.box(client_id, parts.portal.wishes(client_id) if account["job"] in portal.SEES_WISHES else (), needed, access.of(account).adds_papers and account["job"] not in NEW_BUSINESS)

    @app.post("/own-tasks/{number}")
    def own_task_is_done(number: str, account=Depends(person)):
        control = parts.saving.contacts
        task = control.find_task(number)
        if not task or task["owner"] != account["person"]:
            raise NotFound(account)
        if task["status"] != contacts.OPEN:
            raise saving.AlreadyDone
        control.change_task(task, account, rules.stamp(clock()), status=contacts.DONE)
        return RedirectResponse("/", status_code=303)

    @app.post("/changes/{number}")
    def leader_decides(number: int, decision: str = Form(), account=Depends(adder)):
        row = parts.saving.changes.waiting(number)
        if account["job"] not in TEAM_LEADER | {possible.HEAD} or row and parts.saving.changes.confirmer(row["client_id"]) != account["job"]:
            raise NotFound(account)
        parts.saving.team_leader_decides(number, account, decision == "confirm")
        return RedirectResponse("/check", status_code=303)

    def undo_text(item, account):
        if item["state"] not in (saving.SAVED, saving.CONFIRMED) or not may_undo(item, account):
            return ""
        return added_page.undo_button(item, why_not_undo(item, account))

    def why_not_undo(item, account):
        """A new client can be undone only until the checks of the application have started."""
        reason = parts.saving.why_not_undo(item)
        if not reason and (item["reading"] or {}).get("type") == saving.FORM and item["client_id"] in possible_clients():
            can = parts.section.can_be_undone(item["client_id"], account["name"])
            return say("new_clients_not_reached") if can is None else None if can else say("checks_have_started")
        return reason

    def may_undo(item, account):
        return item["who"] == account["name"] or account["job"] in TEAM_LEADER or support.decides(account) and (item["reading"] or {}).get("type") in saving.PERMISSIONS

    @app.post("/added/{number}/undo", response_class=HTMLResponse)
    def undo(number: int, why: str = Form(""), account=Depends(adder)):
        item = parts.intake.get(number)
        if not item or not may_undo(item, account):
            raise NotFound(account)
        try:
            if why in saving.WHY_UNDO and item["state"] != saving.UNDONE and (reason := why_not_undo(item, account)):
                raise saving.CannotUndo(reason)
            parts.saving.undo(number, account, why)
        except saving.WhyNeeded:
            return page("Not undone", pages.message(say("undo_reason_needed")) + added_page.undo_form(number), account, "/added")
        except saving.CannotUndo as reason:
            return page("Not undone", pages.message(str(reason)), account, "/added")
        return RedirectResponse("/added", status_code=303)

    async def boxes_of_the_page(request: Request):
        return await request.form()

    def is_scanned_form(item):
        return bool(item["reading"]) and item["reading"]["type"] == saving.FORM and item["reading"].get("is_picture")

    def rest_of_the_form(item, account, sent):
        """The values that the part behind "New clients" needs from the same form, for the same page and the same click."""
        if not is_scanned_form(item) or not may_decide(item, account):
            return ""
        try:
            return new_clients_page.rest(parts.section.form(item["id"], account["name"]), sent)
        except section.NotReached:
            return new_clients_page.rest({"ready": False}, {})

    def check_view(item, account, read, failed, different=False, way=None, rest=()):
        words = [one.words for one in failed] if failed else item["failed"]
        client = read["client"] or {}
        ways = parts.saving.changes.ways(client.get("client"), parts.saving.sender(item))
        held = parts.saving.changes.held(client.get("client"), client.get("person"))
        twins = next((one.twins for one in (failed or parts.saving.failed_checks(read)) if one.twins), ())
        return page(item["name"], check_page.body(item, read, words, twins, "F" in access.of(account).groups, may_decide(item, account), different, ways, way, held, found.fields, hints(item), decided_by(item), rest_of_the_form(item, account, dict(rest))), account, "/check")

    @app.get("/added/{number}", response_class=HTMLResponse)
    def one_added(number: int, account=Depends(adder)):
        item = parts.intake.get(number)
        if item and not may_open(item, account) and item["who"] == account["name"]:
            return page(item["name"], added_page.only_the_state(item, undo_text(item, account)), account, "/added")
        item = added_item(number, account)
        if item["state"] == saving.CHECK:
            opened.setdefault((account["name"], number), clock())
            return check_view(item, account, item["reading"], [])
        return page(item["name"], hints(item) + added_page.body(item, "F" in access.of(account).groups, undo_text(item, account), found.fields) + reply_button(item, account), account, "/added")

    @app.post("/added/{number}/confirm", response_class=HTMLResponse)
    def confirm(number: int, sent=Depends(boxes_of_the_page), item=Depends(item_to_decide), account=Depends(adder)):
        """Not async, because the part behind "New clients" is asked here, and it may ask the CRM back."""
        rest = {name.removeprefix("rest|"): str(text)[:LONGEST_QUESTION] for name, text in sent.items() if name.startswith("rest|")}
        still_open = [key for key, words in rest.items() if not words.strip() and f"empty|{key}" not in sent]
        rest = {key: words for key, words in rest.items() if key not in still_open}
        problem = say("rest_of_form_open") if still_open else None
        if rest and not problem and is_scanned_form(item) and item["state"] == saving.CHECK:  # the part keeps these values, and the same click confirms them
            try:
                problem = parts.section.form(number, account["name"], {"values": rest, "seconds": seconds_so_far(account, number)}).get("problem")
            except section.NotReached:
                problem = say("new_clients_not_reached")
        with one_by_one:
            return confirm_here(number, sent, item, account, rest, problem)

    def confirm_here(number, sent, item, account, rest, problem):
        typed, client, kind, different = check_page.typed(sent), sent.get("client"), sent.get("kind"), sent.get("different") == "yes"
        failed, client_id = ([saving.Failed(0, problem)], None) if problem else parts.saving.confirm(number, account, seconds_so_far(account, number), typed, client, kind, different, sent.get("way"), note_page.typed(sent), sent.get("original"))
        if failed:
            if passing.asks(item) and sent.get("note|complaint") == "Yes" and parts.passing.is_email(item):
                parts.saving.keep_yes(number)
                parts.passing.after_answer(number, account, seconds_so_far(account, number))
                item = parts.intake.get(number)
            return check_view(item, account, parts.saving.corrected(item["reading"], typed, kind, client, note_page.typed(sent))[0], failed, different, sent.get("way"), rest)
        parts.passing.after_answer(number, account, seconds_so_far(account, number))
        opened.pop((account["name"], number), None)
        return RedirectResponse(f"/added/{number}" if passing.unhappy(parts.intake.get(number)) else f"/clients/{client_id}", status_code=303)  # a call or a note that is a complaint still needs the day

    @app.post("/added/{number}/pass-on", response_class=HTMLResponse)
    def pass_on(number: int, day: str = Form(""), item=Depends(added_item), account=Depends(adder)):
        try:
            parts.passing.by_person(item, account, seconds_so_far(account, number), day)
        except passing.NotReached:
            return page("Not passed on", pages.message(say("complaints_not_reached")), account)
        except passing.NoSuchDay:
            return page("Not passed on", pages.message(say("day_not_later")) + hints(item), account)
        return RedirectResponse(f"/added/{number}", status_code=303)

    # Replies to a client

    def may_reply(contact, account):
        return bool(contact) and contact["direction"] == "From client" and access.of(account).adds_papers and "B" in access.of(account).groups

    def reply_button(item, account):
        contact = next((row for row in parts.database.rows("contacts") if row["_item"] == item["id"]), None)
        return reply_page.button(contact["contact_id"]) if may_reply(contact, account) and contact["client_id"] not in possible_clients() and not (item["reading"]["note"] or {}).get("passed") else ""

    @app.post("/contacts/{contact_id}/reply", response_class=HTMLResponse)
    def draft_a_reply(contact_id: str, account=Depends(adder)):
        contact = parts.replies.contact(contact_id)
        if not may_reply(contact, account):
            raise NotFound(account)
        problem = parts.replies.why_not(contact)
        if not problem:
            try:
                with asker.model.a_person_waits():
                    number, problem = parts.replies.draft(contact, access.of(account), account)
            except ModelStopped:
                problem = say("ai_not_running")
        return page("No draft", pages.message(problem), account) if problem else RedirectResponse(f"/replies/{number}", status_code=303)

    def reply_of(number: int, account=Depends(adder)):
        draft = parts.replies.get(number, account["name"])
        if not draft or not parts.replies.contact(draft["contact_id"]):
            raise NotFound(account)
        return draft

    def reply_view(draft, account, words=None, problem=""):
        contact = parts.replies.contact(draft["contact_id"])
        return page("Reply to the client", reply_page.body(draft, parts.replies.words_of(contact), *parts.replies.address(contact), words, problem), account)

    @app.get("/replies/{number}", response_class=HTMLResponse)
    def one_reply(draft=Depends(reply_of), account=Depends(adder)):
        opened.setdefault((account["name"], f"reply {draft['id']}"), clock())
        return reply_view(draft, account)

    @app.post("/replies/{number}", response_class=HTMLResponse)
    def decide_reply(draft=Depends(reply_of), do: str = Form(), words: str = Form(""), account=Depends(adder)):
        seconds = seconds_so_far(account, f"reply {draft['id']}")
        if do != "send":
            parts.replies.not_used(draft, account, seconds)
        elif problem := parts.replies.send(draft, words[:replies.LONGEST], account, seconds):
            return reply_view(draft, account, words, problem)
        return RedirectResponse(f"/clients/{draft['client_id']}", status_code=303)

    @app.post("/added/{number}/not-used")
    def not_used(number: int, item=Depends(item_to_decide), account=Depends(adder)):
        parts.saving.reject(number, account, seconds_so_far(account, number))
        return RedirectResponse("/check", status_code=303)

    @app.post("/added/{number}/same-person")
    def same_person(number: int, same: str = Form(), item=Depends(item_to_decide), account=Depends(adder)):
        if not parts.saving.is_client(same):
            raise NotFound(account)
        parts.saving.same_person(number, account, seconds_so_far(account, number), same)
        return RedirectResponse(f"/clients/{same}", status_code=303)

    @app.get("/added/{number}/part/{detail}")
    def one_part(detail: int, item=Depends(added_item), account=Depends(adder)):
        """The place of one detail on a scan, cut out and larger, for a person who compares the two readings. detail: its number in the list."""
        values = (item["reading"] or {}).get("values") or []
        one = values[detail] if 0 <= detail < len(values) else {}
        if not one.get("spot") or one["key"] in added_page.GROUP_F and "F" not in access.of(account).groups:
            raise NotFound(account)
        return Response(files.part(item["name"], saves.read(parts.intake.place_of(item["file"])), one["spot"]), media_type="image/jpeg")

    @app.get("/added/{number}/file")
    def added_file(item=Depends(added_item), account=Depends(adder)):
        if not item["file"]:  # a note has no file
            raise NotFound(account)
        return as_file(item["name"], item["file"])

    def as_file(name, file):
        kind = files.KINDS[files.kind_of(name)]
        return FileResponse(parts.intake.place_of(file), media_type="text/plain" if kind == "message/rfc822" else kind, content_disposition_type="inline")

    # The record, and one person's data

    @app.get("/record", response_class=HTMLResponse)
    def the_record(who: str = "", client: str = "", start: str = "", end: str = "", page_number: str = Query("1", alias="page"), account=Depends(person)):
        if account["job"] not in READS_THE_RECORD | DPO:
            raise NotFound(account)
        client = client.strip().upper()
        may = access.of(account)

        def seen():
            return list(record_page.seen_by(parts.log.all(), may, account["job"] in MLRO, client, hidden_from(account)))
        rows = seen()
        if may.one_at_a_time and any(row["client_id"] == client for row in rows):  # the details of one client are opened now
            note_down(account, "Opened the details of a client in the record", client)
            rows = seen()
        return page("Record", (new_clients_page.views("/record", account["job"]) if account["job"] in new_clients_page.READS_ITS_RECORD else "") + record_page.body(rows, parts.log.first_change(), who, client, start, end, int(page_number) if page_number.isdecimal() else 1), account, "/record")

    def officer(account=Depends(person)):
        if account["job"] not in DPO:
            raise NotFound(account)
        return account

    @app.get("/one-person", response_class=HTMLResponse)
    def find_one_person(find: str = "", account=Depends(officer)):
        rows = found.find_clients(access.of(account), find) if find.strip() else []
        if len(rows) == 1:
            return RedirectResponse(f"/one-person/{rows[0]['client_id']}", status_code=303)
        result = f"<p>{escape(say('too_many_clients', count=len(rows)) if rows else say('no_record_fits'))}</p>\n" if find.strip() else ""
        return page("One person's data", find_form(find, "/one-person", "Find a person") + result, account, "/one-person")

    @app.get("/one-person/{client_id}", response_class=HTMLResponse)
    def one_persons_page(client_id: str, account=Depends(officer)):
        rows = found.find("clients", access.of(account), client_id=client_id)
        if not rows:
            raise NotFound(account)
        note_down(account, "Opened the page to collect one person's data", client_id)
        return page(f"One person's data: {rows[0]['client_name']}, {client_id}", one_person.body(rows[0], one_person.people_of(found, access.of(account), client_id)), account, "/one-person", client=client_id)

    @app.post("/one-person/{client_id}")
    def one_persons_data(client_id: str, one: str = Form(alias="person"), account=Depends(officer)):
        may = access.of(account)
        clients = found.find("clients", may, client_id=client_id)
        chosen = next((row for row in one_person.people_of(found, may, client_id) if row["person_id"] == one), None) if clients else None
        if not chosen:
            raise NotFound(account)
        application = None
        if possible.mark(clients[0]) or parts.new_clients.came_through(client_id):
            try:
                application = parts.section.copy(client_id, account["name"])
            except section.NotReached:
                return page("Not collected", pages.message(say("new_clients_not_reached")), account, "/one-person", client=client_id)
        data = one_person.collect(found, may, clients[0], chosen, rules.TODAY.isoformat(), parts.intake.place_of, application, parts.updates.of(client_id),
                                  [(one["day"], parts.portal.wishes_form(one["id"])[1]) for one in parts.portal.wishes(client_id)])
        note_down(account, "Collected one person's data", client_id, f"{chosen['full_name']}, {one}")
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="data-{one}.pdf"'})

    # The accounts

    def admin(account=Depends(person)):
        if account["job"] not in ADMIN:
            raise NotFound(account)
        return account

    def accounts_view(account, problem="", password=None, sent=None):
        rows = staff.all()
        jobs = sorted({*rules.value("who_sees_what"), *(row["job"] for row in rows)})
        parts.staff_list[:] = staff.as_list()  # tasks and names go by this list
        return page("Accounts", accounts_page.body(rows, jobs, sorted({row["team"] for row in rows}), account["name"], problem, password, sent), account, "/accounts")

    @app.get("/accounts", response_class=HTMLResponse)
    def all_accounts(account=Depends(admin)):
        return accounts_view(account)

    def known(job, team):
        rows = staff.all()
        return job in {*rules.value("who_sees_what"), *(row["job"] for row in rows)} and team in {row["team"] for row in rows}

    @app.post("/accounts", response_class=HTMLResponse)
    def add_an_account(name: str = Form(""), new: str = Form("", alias="person"), job: str = Form(""), team: str = Form(""), account=Depends(admin)):
        if not known(job, team):
            raise NotFound(account)
        try:
            password = staff.add(name, new, job, team)
        except accounts.NotAdded as problem:
            return accounts_view(account, str(problem), sent={"name": name, "person": new, "job": job, "team": team})
        note_down(account, "Added an account", details=f"{name.strip()}, {new}", new=f"{job}, {team}")
        return accounts_view(account, password=(name.strip(), password))

    @app.post("/accounts/{name}", response_class=HTMLResponse)
    def change_an_account(name: str, do: str = Form(), job: str = Form(""), team: str = Form(""), account=Depends(admin)):
        row = next((row for row in staff.all() if row["name"] == name), None)
        states = {"lock": "Locked", "close": "Closed", "open": "Active"}
        if not row or name == account["name"] or do not in (*states, "unlock", "password", "move") or do == "move" and not known(job, team):
            raise NotFound(account)
        if do == "password":
            password = staff.new_password(name)
            note_down(account, "Gave a new password", details=name)
            return accounts_view(account, password=(name, password))
        if do == "unlock":
            staff.unlock(name)
            note_down(account, "Unlocked an account", details=name)
        elif do == "move":
            staff.change(name, job=job, team=team)
            note_down(account, "Moved an account", details=name, old=f"{row['job']}, {row['team']}", new=f"{job}, {team}")
        else:
            staff.change(name, status=states[do])
            note_down(account, "Changed the status of an account", details=name, old=row["status"], new=states[do])
        return RedirectResponse("/accounts", status_code=303)

    # The link for the other tools

    def for_new_clients(request: Request):
        """Only the part behind the section opens these addresses."""
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        try:
            right = parts.link.tool_of(key if kind == "Bearer" else "") == link.NEW_CLIENTS
        except link.NoKey:
            right = False
        if not right:
            note_down({"person": "Another tool: not known"}, "Refused", details="Asked for new clients through the link without the right key")
            raise HTTPException(401)

    def in_the_link(work, *sent):
        """The answers of the link: 404 no such client or paper, 409 the client or the old value is another one, 400 a line that does not fit."""
        try:
            return work(*sent)
        except new_clients_link.NotFound as error:
            raise HTTPException(404) from error
        except new_clients_link.Refused as error:
            raise HTTPException(409) from error
        except new_clients_link.Wrong as error:
            raise HTTPException(400, str(error)) from error

    async def line_of(request: Request):
        try:
            sent = json.loads(await request.body())
        except ValueError:
            sent = None
        if not isinstance(sent, dict):
            raise HTTPException(400)
        return sent

    def has_open_complaint(client_id):
        """Also one that still waits here. Without an answer of the complaints agent nobody can say "No", so the part tries again later."""
        if any(passing.unhappy(item) or passing.asks(item) and item["state"] == saving.CHECK for item in parts.intake.all() if client_id in (item["client_id"], ((item["reading"] or {}).get("client") or {}).get("client"))):
            return True
        try:
            return any(row.get("open") == "Yes" for row in found.others.neighbours[others.COMPLAINTS].ask(name="", level="open", client=client_id))
        except neighbours.NotOpen as error:
            raise HTTPException(503) from error

    @app.get("/link/new-clients", dependencies=[Depends(for_new_clients)])
    def the_new_clients():
        return {"clients": parts.new_clients.all()}

    @app.get("/link/new-clients-forms", dependencies=[Depends(for_new_clients)])
    def the_scanned_forms():
        return {"forms": parts.new_clients.forms()}

    @app.get("/link/new-clients-forms/{form_id}", dependencies=[Depends(for_new_clients)])
    def one_scanned_form(form_id: str):
        name, data = in_the_link(parts.new_clients.form, form_id)
        return Response(data, media_type=files.KINDS[files.kind_of(name)])

    @app.get("/link/new-clients/{client_id}", dependencies=[Depends(for_new_clients)])
    def one_new_client(client_id: str):
        return in_the_link(parts.new_clients.one, client_id, has_open_complaint)

    @app.get("/link/new-clients/{client_id}/papers/{paper_id}", dependencies=[Depends(for_new_clients)])
    def paper_of_a_new_client(client_id: str, paper_id: str):
        name, data = in_the_link(parts.new_clients.file, client_id, paper_id)
        return Response(data, media_type=files.KINDS[files.kind_of(name)])

    @app.post("/link/new-clients/{client_id}/papers", dependencies=[Depends(for_new_clients)])
    def paper_from_the_part(client_id: str, sent=Depends(line_of)):
        return {"paper_id": in_the_link(parts.new_clients.add_paper, client_id, sent, rules.stamp(clock()))}

    @app.post("/link/new-clients/{client_id}/{what}", dependencies=[Depends(for_new_clients)])
    def line_from_the_part(client_id: str, what: str, sent=Depends(line_of)):
        work = {"contacts": parts.new_clients.add_contact, "status": parts.new_clients.set_status, "prepared-changes": parts.new_clients.prepare, "changes": parts.new_clients.take}.get(what)
        if not work:
            raise HTTPException(404)
        in_the_link(work, client_id, sent, rules.stamp(clock()))
        return {"done": True}

    def refused(request, only):
        """For an address that belongs to one tool. The answer for everybody else, or nothing."""
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        try:
            tool = parts.link.tool_of(key if kind == "Bearer" else "")
        except link.NoKey:
            return JSONResponse({"error": "no key"}, status_code=401)
        return None if tool == only else JSONResponse({"error": "not for this tool"}, status_code=403)

    @app.get("/link/core-admin")
    def clients_for_core_admin(request: Request):
        """All clients whose account is open, with what core admin must know before it sends something. It asks often, so the record holds only the first answer since the start."""
        if no := refused(request, link.CORE_ADMIN):
            return no
        try:
            given = parts.core_admin.whole()
        except core_admin.NotReady:
            return JSONResponse({"error": "not ready"}, status_code=503)
        if not told_core_admin:
            told_core_admin.append(True)
            note_down({"person": f"Another tool: {link.CORE_ADMIN}"}, "Read through the link", details=f"The list of open clients, {len(given['clients'])}. Since this start it may read it at any time")
        return given

    @app.get("/link/paper-readings/{file}")
    def readings_for_the_portal(file: str, request: Request):
        """Both readings of a paper that the portal sent, only for the portal (PQ57)."""
        if no := refused(request, link.PORTAL):
            return no
        try:
            given = parts.portal.readings(file)
        except portal.NotFound:
            return JSONResponse({"error": "not found"}, status_code=404)
        if given["ready"]:
            note_down({"person": f"Another tool: {link.PORTAL}"}, "Read through the link", parts.portal.client_of(file), "The readings of a paper that the client sent on the portal")
        return given

    @app.get("/link/application-status/{number}")
    def status_for_the_portal(number: str, request: Request):
        """How far an application from the portal is, in one of five words, only for the portal."""
        if no := refused(request, link.PORTAL):
            return no
        try:
            return parts.portal.application_status(number, parts.section)
        except portal.NotFound:
            return JSONResponse({"error": "not found"}, status_code=404)
        except section.NotReached:
            return JSONResponse({"error": "not ready"}, status_code=503)

    @app.get("/link/{part}")
    def for_another_tool(part: str, request: Request, client_id: str = None):
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        try:
            tool = parts.link.tool_of(key if kind == "Bearer" else "")
        except link.NoKey:
            note_down({"person": "Another tool: not known"}, "Refused", details=f"Asked through the link without a right key, for {part if part in found.fields.parts else 'a list that does not exist'}")
            return JSONResponse({"error": "no key"}, status_code=401)
        who = {"person": f"Another tool: {tool}"}
        try:
            rows = parts.link.rows(tool, part, client_id)
        except link.NotForThisTool:
            note_down(who, "Refused", details=f"Asked through the link for {part}")
            return JSONResponse({"error": "not for this tool"}, status_code=403)
        note_down(who, "Read through the link", client_id if rows else None, f"{part}, {len(rows)} rows")
        return {"rows": rows}

    # Tests

    @app.get("/tests", response_class=HTMLResponse)
    def tests(run: str = "", account=Depends(team_leader)):
        return page("Tests", testpage.body(parts.test_runs, run, parts.final_test), account, "/tests")

    @app.post("/tests")
    def start_a_test(part: str = Form(testruns.QUESTIONS), account=Depends(team_leader)):
        if part in (testruns.QUESTIONS, testruns.ONLY_RECORDS, testruns.PAPERS, *testruns.FILES, testruns.NOTES):
            parts.test_runs.start(part)
        return RedirectResponse("/tests", status_code=303)

    @app.post("/tests/final", response_class=HTMLResponse)
    def start_the_final_test(account=Depends(team_leader)):
        if problems := parts.final_test.start() if parts.final_test.there() else [say("nothing_found")]:
            return page("Tests", "".join(pages.message(one) for one in problems) + '<p><a href="/tests">Back to the tests</a></p>\n', account, "/tests")
        return RedirectResponse("/tests", status_code=303)

    # What the AI did

    def by_ai_reader(account=Depends(person)):
        if account["job"] not in {job for pair in rules.value("second_check_by").values() for job in pair}:
            raise NotFound(account)
        return account

    def job_of(name):
        return next((row[2] for row in parts.staff_list if row[0] == name), None)

    def hidden_from(account):
        """The possible clients, for a person who may not see their papers."""
        return set() if access.of(account).possible == "all" else possible_clients()

    def saved_alone(account):
        """What the AI did alone, the newest first, with what this person may do with each line."""
        items = {item["save_id"]: item for item in parts.intake.all() if item["save_id"]}
        rows = []
        hidden = hidden_from(account)
        for row in reversed(parts.database.rows("ai_saves")):
            if row["client_id"] in hidden:
                continue
            item = items[row["save_id"]]
            paper = not (item["reading"] or {}).get("note") and re.search(r"as (D\d+)$", row["what_was_done"])
            waits = row["second_check"].startswith(saving.CHECK_NEEDED)
            rows.append(row | {"opens": may_open(item, account), "checks": waits and parts.saving.checker(item, job_of) == account["job"] and item["who"] != account["name"],
                               "item": item["id"], "may_undo": item["state"] == saving.SAVED and may_undo(item, account) and not why_not_undo(item, account),
                               "address": f"/papers/{paper[1]}" if paper else f"/added/{item['id']}"})
        return rows if account["job"] in TEAM_LEADER else [row for row in rows if row["checks"]]

    @app.get("/by-ai", response_class=HTMLResponse)
    def by_ai(account=Depends(by_ai_reader)):
        return by_ai_view(account)

    def by_ai_view(account, problem=""):
        control = parts.saving.gate
        if account["job"] in TEAM_LEADER:
            body = by_ai_page.for_the_team_leader(control.may_work_alone(gate.PAPERS_AND_NOTES), control.uses(), saved_alone(account), [row for row in parts.database.rows("suggestions")[::-1] if row["client_id"] not in hidden_from(account)],
                                                  access.of(account).groups, found.row_group, parts.saving.missing_lines())
        else:
            body = (new_clients_page.views("/by-ai", account["job"]) if account["job"] == possible.HEAD else "") + by_ai_page.for_a_checker(saved_alone(account))
        return page("Added by the AI", pages.message(problem) + body, account, "/by-ai")

    @app.post("/by-ai/switch", response_class=HTMLResponse)
    def switch(turn: str = Form(), reason: str = Form(""), account=Depends(team_leader)):
        try:
            parts.saving.gate.switch(turn == "on", account, rules.stamp(clock()), reason)
        except gate.ReasonNeeded:
            return by_ai_view(account, say("reason_needed"))
        return RedirectResponse("/by-ai", status_code=303)

    @app.post("/by-ai/{number}/checked", response_class=HTMLResponse)
    def second_check(number: str, result: str = Form(), kind: str = Form(""), account=Depends(by_ai_reader)):
        row = next((row for row in saved_alone(account) if row["save_id"] == number), None)
        if row and row["opens"] and not row["second_check"].startswith(saving.CHECK_NEEDED):
            raise saving.AlreadyDone
        if not row or not row["checks"]:
            raise NotFound(account)
        try:
            parts.saving.second_check(number, account, None if result == "Right" else kind)
        except saving.KindNeeded:
            return by_ai_view(account, say("kind_needed"))
        return RedirectResponse("/by-ai", status_code=303)

    # Clients

    def find_form(words="", address="/clients", label="Find a client"):  # for a person who sees one client at a time
        return f"""<form method="get" action="{address}" class="bar"><label>{label}
<input name="find" size="40" value="{escape(words)}"></label><button>Find</button></form>
<p class="note">Type a name, a client number, a phone number or an email address.</p>
"""

    def today_list(account, with_the_ai):
        items = parts.attention.today(access.of(account), account)
        facts = [fact for _, fact in items]
        return attention_page.today(items, parts.lines.write(facts) if with_the_ai else [fact.text for fact in facts], client_names())

    def sees_today(account):
        may = access.of(account)
        return "A" in may.groups and not may.one_at_a_time

    @app.get("/today", response_class=HTMLResponse)
    def today(account=Depends(reader)):
        """The list again, with the words of the AI. The page of Home asks for it after it has opened."""
        if not sees_today(account):
            raise NotFound(account)
        return HTMLResponse(today_list(account, True))

    @app.get("/", response_class=HTMLResponse)
    def home(account=Depends(person)):
        warning = pages.message(say("holidays_end", date=pages.day(rules.holidays_end().isoformat()))) if account["job"] in TEAM_LEADER and rules.holidays_end_soon() else ""
        may = access.of(account)
        listed = '<section class="today"><h2 id="today" class="unseen">Today, the most urgent first</h2>\n' + warning + attention_page.with_the_ai("/today", today_list(account, False)) + "</section>\n" if sees_today(account) else ""
        if "A" not in may.groups:
            listed = f"<p>{say('no_client_access')}</p>\n"
        elif may.one_at_a_time:
            listed = find_form()
        side = home_page.side(to_check(account), [row for row in parts.saving.contacts.tasks(account) if parts.saving.contacts.owns(row, account)], client_names(), prepared_for(account)) if may.adds_papers else portal_page.own_tasks([row for row in parts.saving.contacts.tasks(account) if row["owner"] == account["person"]], client_names())
        return page(HOME, home_page.body(account["person"], listed + of_new_clients(account, home_page.SHOWN), side), account, heading=False)

    @app.get("/find", response_class=HTMLResponse)
    def hits(words: str = "", account=Depends(reader)):
        """The clients under the search bar. Who sees one person at a time gets a name only when it is the only one."""
        rows = found.find_clients(access.of(account), words) if words.strip() else []
        return HTMLResponse(answer_page.hits(rows[:HITS] if not access.of(account).one_at_a_time or len(rows) == 1 else []))

    def client_views(may, person):
        """{view: (name, the clients in it, or nothing when they are asked for only on the view)}. Each view follows a rule of the Today list, so it holds only what this person may see."""
        late = parts.attention
        payments = [row["client_id"] for part, end in (("withdrawals", "date_paid"), ("transfers", "date_finished")) if found.visible(part, may) for row in found.find(part, may) if not row[end]]
        views = {"": ("All clients", None)}
        views |= {"mine": ("My clients", {row["client_id"] for row in found.find("clients", may) if row["looked_after_by"] == person})} if person in parts.owners.advisers() else {}
        views |= {"call-back": ("Waiting for a call back", {fact.client for fact in late.promises(may)})} if "B" in may.groups else {}
        views |= {"payment": ("Payment not finished", set(payments))} if "D" in may.groups else {}
        views |= {"support": ("Asked for support", {fact.client for fact in late.requests(may)})} if "C" in may.groups else {}
        views |= {"complaint": ("Open complaint", None)} if found.visible(others.COMPLAINTS, may) else {}
        return views

    def also_found(rows):
        """Possible clients are not in the list. A person who looks for one by name still finds the page."""
        lines = "".join(f'<li><a href="/clients/{row["client_id"]}">{escape(row["client_name"])}</a>, {row["client_id"]}: {escape(possible.mark(row))}</li>\n' for row in rows)
        return f'<section class="box"><h2>Not in this list</h2><ul class="items">{lines}</ul></section>\n' if lines else ""

    @app.get("/new-clients/new", response_class=HTMLResponse)
    def type_in_a_client(account=Depends(new_business)):
        return page("Type in a new client", new_clients_page.form(found.fields), account, "/new-clients")

    @app.post("/new-clients/new", response_class=HTMLResponse)
    async def typed_in_client(request: Request, account=Depends(new_business)):
        sent = {key: str(value)[:LONGEST_QUESTION] for key, value in (await request.form()).items()}
        suspicion.keep_out(*sent.values())
        whole, people = new_clients_page.typed(sent)
        failed, client_id = parts.saving.typed_in(whole, people, account, sent.get("different") == "yes")
        if failed:
            twins = next((one.twins for one in failed if one.twins), ())
            return page("Type in a new client", new_clients_page.form(found.fields, sent, [one.words for one in failed], twins), account, "/new-clients")
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    @app.api_route("/new-clients", methods=["GET", "POST"])
    @app.api_route("/new-clients/{rest:path}", methods=["GET", "POST"])
    async def new_clients(request: Request, account=Depends(reader)):
        """A page of the part behind the section. The CRM knows who asks, and the part checks the job again. Nothing that the browser says about a person goes on."""
        if access.of(account).possible == "nothing":
            raise NotFound(account)
        body = await request.body()
        if len(body) > LARGEST_FORM:
            raise NotFound(account)
        address = quote(request.url.path) + (f"?{request.url.query}" if request.url.query else "")
        try:
            reply = await run_in_threadpool(parts.section.send, request.method, address, account["name"], body or None, request.headers.get("content-type"))
        except section.NotReached:
            mine = [row for row in found.find("clients", access.of(account)) if possible.mark(row)] if account["job"] in NEW_BUSINESS and request.url.path == "/new-clients" else None
            return HTMLResponse(page("New clients", pages.message(say("new_clients_not_reached")) + (new_clients_page.body(mine) if mine is not None else ""), account, "/new-clients"), status_code=503)
        headers = {name: reply.headers[name] for name in section.PASSED_ON if name in reply.headers}
        if not reply.is_page or 300 <= reply.status < 400:
            return Response(reply.body, status_code=reply.status, headers=headers)
        return HTMLResponse(page(reply.title, reply.body.decode("utf-8", "replace"), account, PLACES.get(reply.place, "/new-clients"), heading=False, style=section.STYLE), status_code=reply.status)

    def chosen_clients(sent, may, person):
        """(what the person chose, the views, the rows of the view, the rows after the filters, a problem in words, the fields, the possible clients that also fit the words)"""
        views, fields = client_views(may, person), found.fields.parts["clients"].fields
        choice = clients_page.Choice(sent.get("view", "") if sent.get("view") in views else "", str(sent.get("find", "")).strip()[:LONGEST_QUESTION], tuple((key, str(sent[key])) for key in clients_page.FILTERS if sent.get(key)),
                                     sort if (sort := str(sent.get("sort", ""))).lstrip("-") in (*clients_page.COLUMNS, clients_page.LAST) else "", str(sent.get("preview", "")))
        rows, problem, wanted = found.find_clients(may, choice.find) if choice.find else found.find("clients", may), "", views[choice.view][1]
        beside, rows = also_found([row for row in rows if possible.mark(row)] if choice.find and not choice.view else ()), [row for row in rows if not possible.mark(row)]
        if choice.view == "complaint":
            try:
                wanted = {row["client_id"] for row in found.find(others.COMPLAINTS, may) if row.get("open") == "Yes"}
            except neighbours.NotOpen:
                wanted, problem = set(), say("complaints_not_open")
        rows = [row for row in rows if wanted is None or row["client_id"] in wanted]
        if "B" in may.groups:
            last = {}
            for row in found.find("contacts", may):
                last[row["client_id"]] = max(last.get(row["client_id"], ""), row["date"])
            rows = [row | {clients_page.LAST: last.get(row["client_id"])} for row in rows]
        return choice, views, rows, choice.pick(rows), problem, fields, beside

    @app.get("/clients", response_class=HTMLResponse)
    def clients(request: Request, find: str = "", account=Depends(reader)):
        may, words = access.of(account), find.strip()
        if may.one_at_a_time:
            rows = found.find_clients(may, words) if words else []
            result = say("one_client_only") if not words else say("no_record_fits") if not rows else say("too_many_clients", count=len(rows)) if len(rows) > 1 else ""
            return page("Clients", find_form(words) + (f"<p>{escape(result)}</p>\n" if result else f'<p><a href="/clients/{rows[0]["client_id"]}">{escape(rows[0]["client_name"])}, {rows[0]["client_id"]}</a></p>\n'), account, "/clients")
        choice, views, everyone, rows, problem, fields, beside = chosen_clients(dict(request.query_params), may, account["person"])
        marks = {client: say("today_promise") for client in views["call-back"][1]} if "call-back" in views else {}
        one = next((row for row in rows if row["client_id"] == choice.preview), None)
        last = max(((row["date"], row["what_was_said"]) for row in found.find("contacts", may, client_id=one["client_id"])), default=None) if one and "B" in may.groups else None
        body = clients_page.body(choice, [(key, name, len(found_in) if found_in is not None else None) for key, (name, found_in) in views.items()], everyone, rows, fields, marks, clients_page.preview(choice, one, fields, last) if one else "", beside)
        return page("Clients", pages.message(problem) + body, account, "/clients")

    @app.post("/clients/spreadsheet")
    async def clients_as_spreadsheet(request: Request, account=Depends(reader)):
        """The list on the screen as a file, made again with the access of now. It is kept in the list of spreadsheets like an answer."""
        may, sent = access.of(account), {key: str(value) for key, value in (await request.form()).items()}
        if may.one_at_a_time:
            raise NotFound(account)
        choice, views, _, rows, _, fields, _ = chosen_clients(sent, may, account["person"])
        if not rows:
            raise NotFound(account)
        asked_for, now = f"The list of clients: {choice.in_words(views[choice.view][0], fields)}", datetime.fromtimestamp(clock()).isoformat(timespec="seconds")
        parts.spreadsheets.add(account, now, asked_for, False, len(rows), "Made")
        note_down(account, "Made a spreadsheet", None, f"{len(rows)} rows. {asked_for}")
        listed = spreadsheet.Listed(found.fields.parts["clients"], clients_page.columns(fields, rows), rows, asked_for)
        return Response(spreadsheet.file([listed], [("Asked by", f"{account['person']}, {account['job']}"), ("Made on", pages.day(now))]), media_type=spreadsheet.TYPE, headers={"Content-Disposition": 'attachment; filename="clients.xlsx"'})

    @app.get("/clients/{client_id}", response_class=HTMLResponse)
    def client(client_id: str, show: str = "", part: str = "", account=Depends(reader)):
        rows = parts.saving.not_confirmed(client_id)
        if rows and confirms_scans(account) or support.decides(account):
            opened.setdefault((account["name"], client_id), clock())
        seen = client_view(client_id, account, rows, show=show if show in client_page.KINDS_SHOWN else "", open_part=part)
        note_down(account, "Opened a client page", client_id)
        return seen

    @app.post("/clients/{client_id}/adviser")
    def give_client(client_id: str, adviser: str = Form(""), account=Depends(team_leader)):
        if adviser not in parts.owners.advisers() or not [row for row in found.find("clients", access.of(account), client_id=client_id) if not possible.mark(row)]:
            raise NotFound(account)
        parts.owners.give(client_id, adviser, account, rules.stamp(clock()))
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    @app.post("/clients/{client_id}/pin")
    def pin_entry(client_id: str, contact: str = Form(""), account=Depends(adder)):
        """Only an entry of this client that the person can see."""
        if not parts.saving.is_client(client_id) or contact and contact not in {row["contact_id"] for row in found.find("contacts", access.of(account), client_id=client_id)}:
            raise NotFound(account)
        parts.owners.pin(client_id, contact, account, rules.stamp(clock()))
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    def before_a_call(client_id, may):
        """The summary before a call. Nothing for a person who may not see contacts."""
        if "B" not in may.groups:
            return ""
        facts = parts.attention.before_you_call(may, client_id)
        return ('<section class="box warn"><h2>Before you call</h2>\n' if facts else '<section class="box"><h2>Before you call</h2>\n') + attention_page.with_the_ai(f"/clients/{client_id}/summary", attention_page.summary(facts, [fact.text for fact in facts])) + "</section>\n"

    def coming_up(client_id, may, account):
        """The open tasks of a client, the earliest first, and which of them this person may change."""
        if "B" not in may.groups:
            return None
        rows = sorted((row for row in found.find("tasks", may, client_id=client_id) if row["status"] == contacts.OPEN), key=lambda row: (not row["due"], row["due"] or "", row["task_id"]))
        return {"rows": rows, "may": {row["task_id"] for row in rows if may.adds_papers and parts.saving.contacts.may_change(row, account)}}

    def to_answer(client_id, account):
        """The emails and messages of a client that this person can answer. Not a complaint that was passed on, and not while a payment is on hold."""
        return {row["contact_id"] for row in parts.database.rows("contacts") if row["client_id"] == client_id and row["how"] in ("Email", "Secure message", "Letter") and may_reply(row, account) and not parts.replies.why_not(row)}

    @app.get("/clients/{client_id}/complaint", response_class=HTMLResponse)
    def open_complaint(client_id: str, account=Depends(reader)):
        """The complaints agent is asked after the page has opened, because its answer can take some seconds."""
        may = access.of(account)
        if not found.find("clients", may, client_id=client_id) or not found.visible(others.COMPLAINTS, may):
            raise NotFound(account)
        try:
            rows = [row for row in found.find(others.COMPLAINTS, may, client_id=client_id) if row.get("open") == "Yes"]
        except neighbours.NotOpen:
            return HTMLResponse(f"<p>{escape(say('complaints_not_open'))}</p>\n")
        return HTMLResponse(attention_page.complaints(rows))

    @app.get("/clients/{client_id}/summary", response_class=HTMLResponse)
    def summary(client_id: str, account=Depends(reader)):
        may = access.of(account)
        if "B" not in may.groups or not found.find("clients", may, client_id=client_id):
            raise NotFound(account)
        facts = parts.attention.before_you_call(may, client_id)
        return HTMLResponse(attention_page.summary(facts, parts.lines.write(facts)))

    @app.post("/clients/{client_id}/same", response_class=HTMLResponse)
    def same_or_different(client_id: str, other: str = Form(), decision: str = Form(), reason: str = Form(""), account=Depends(adder)):
        if tuple(sorted((client_id, other))) not in parts.saving.pairs.alike() or decision not in (pairs.SAME, pairs.DIFFERENT):
            raise NotFound(account)
        suspicion.keep_out(reason)
        if not reason.strip():
            return client_view(client_id, account, parts.saving.not_confirmed(client_id), pair_sent={"problem": say("same_reason_needed"), "other": other})
        parts.saving.pairs.decide(client_id, other, decision, " ".join(reason.split()).rstrip("."), account, seconds_so_far(account, client_id), rules.stamp(clock()), parts.saving.add_suggestions)
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    def confirms_scans(account):
        return access.of(account).adds_papers and "F" in access.of(account).groups  # New Business

    def updates_for(client, may, account):
        """What happened in the other tools, as far as this person may know it."""
        if possible.mark(client) and may.possible != "all":
            return []
        return [one for one in parts.updates.of(client["client_id"]) if updates.visible(one["tool"], may, account["job"])]

    def client_view(client_id, account, not_confirmed, failed=(), change=None, support_sent=None, pair_sent=None, show="", open_part=""):
        may = access.of(account)
        rows = found.find("clients", may, client_id=client_id)
        if not rows:
            raise NotFound(account)
        twins = next((one.twins for one in failed if one.twins), ())
        not_confirmed = [row for row in not_confirmed if (may.possible == "all" or not possible.mark(rows[0]) or row["key"] in possible.SHOWN[row["part"]]) and row["key"] not in added_page.GROUP_F or "F" in may.groups]
        return page(f'{rows[0]["client_name"]}, {client_id}', client_page.body(found, may, rows[0], not_confirmed, confirms_scans(account), [one.words for one in failed], twins, (change or {}) if may.adds_papers else None,
                                     {"warnings": [(saving.may_speak(item['reading']), f"/added/{item['id']}" if may.adds_papers and may_open(item, account) else None) for item in parts.saving.permissions_waiting(client_id)],
                                      "waiting": parts.support.waiting(client_id), "may": support.decides(account), "sent": support_sent or {}},
                                     before_a_call(client_id, may), attention_page.needs_attention(client_id, *parts.saving.pairs.of(client_id), may.adds_papers, pair_sent or {}) if "B" in may.groups else "",
                                     (attention_page.complaint(client_id) if "B" in may.groups and found.visible(others.COMPLAINTS, may) else "") + of_the_portal(client_id, account), coming_up(client_id, may, account), to_answer(client_id, account), show, open_part, parts.owners.advisers() if account["job"] in TEAM_LEADER and not possible.mark(rows[0]) else (), parts.owners.pinned(client_id), (bool(possible.mark(rows[0])) or parts.new_clients.came_through(client_id)) and parts.section.practice(), updates_for(rows[0], may, account)), account, "/new-clients" if possible.mark(rows[0]) else "/clients", client=client_id, heading=False)

    @app.post("/clients/{client_id}/contact-details", response_class=HTMLResponse)
    def change_contact_details(client_id: str, person: str = Form(""), address: str = Form(""), phone: str = Form(""), email: str = Form(""), way: str = Form(""), account=Depends(adder)):
        if not parts.saving.is_client(client_id):
            raise NotFound(account)
        problem = parts.saving.change_by_hand(client_id, person, {"address": address, "phone": phone, "email": email}, way, account)
        if problem:
            return client_view(client_id, account, parts.saving.not_confirmed(client_id), change={"problem": problem, "person": person, "address": address, "phone": phone, "email": email, "way": way})
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    # Support notes and permissions, only for Client Care

    def client_care(account=Depends(adder)):
        if not support.decides(account):
            raise NotFound(account)
        return account

    def save_support(one, what, agreed, agreed_on, account):
        suspicion.keep_out(what)
        client_id, contact = one["client_id"], one.get("contact_id")
        if problem := parts.support.problem(what, agreed, agreed_on):
            return client_view(client_id, account, parts.saving.not_confirmed(client_id), support_sent={"problem": problem, "contact": contact, "support": what, "agreed": agreed, "agreed_on": agreed_on})
        parts.support.confirm(one, what, agreed_on, account, seconds_so_far(account, client_id), rules.stamp(clock()))
        return RedirectResponse(f"/clients/{client_id}#support", status_code=303)

    @app.post("/support/{contact}", response_class=HTMLResponse)
    def decide_support(contact: str, do: str = Form(), what: str = Form("", alias="support"), agreed: str = Form(""), agreed_on: str = Form(""), account=Depends(client_care)):
        one = parts.support.find(contact)
        if not one:
            raise saving.AlreadyDone
        if do == "confirm":
            return save_support(one, what, agreed, agreed_on, account)
        parts.support.reject(one, account, seconds_so_far(account, one["client_id"]))
        return RedirectResponse(f"/clients/{one['client_id']}#support", status_code=303)

    @app.post("/clients/{client_id}/support", response_class=HTMLResponse)
    def add_support(client_id: str, what: str = Form("", alias="support"), agreed: str = Form(""), agreed_on: str = Form(""), account=Depends(client_care)):
        if not parts.saving.is_client(client_id):
            raise NotFound(account)
        return save_support({"client_id": client_id}, what, agreed, agreed_on, account)

    @app.post("/support-notes/{number}")
    def change_support(number: str, do: str = Form(), account=Depends(client_care)):
        note = parts.support.row("support_notes", number)
        if not note or do not in ("checked", "remove"):
            raise NotFound(account)
        if do == "checked":
            parts.support.checked(note, account, rules.stamp(clock()))
        else:
            parts.support.end("support_notes", note, account, rules.stamp(clock()))
        return RedirectResponse(f"/clients/{note['client_id']}#support", status_code=303)

    @app.post("/permissions/{number}/end")
    def end_permission(number: str, account=Depends(client_care)):
        row = parts.support.row("permissions", number)
        if not row:
            raise NotFound(account)
        parts.support.end("permissions", row, account, rules.stamp(clock()))
        return RedirectResponse(f"/clients/{row['client_id']}", status_code=303)

    @app.post("/clients/{client_id}/confirm", response_class=HTMLResponse)
    async def confirm_scan(client_id: str, request: Request, account=Depends(reader)):
        if not confirms_scans(account):
            raise NotFound(account)
        sent = await request.form()
        typed = {int(name.removeprefix("detail|")): str(text) for name, text in sent.items() if re.fullmatch(r"detail\|\d+", name)}
        failed = parts.saving.confirm_details(client_id, account, seconds_so_far(account, client_id), typed, sent.get("different") == "yes")
        if failed:
            return client_view(client_id, account, [row | {"value": typed.get(row["number"], row["value"])} for row in parts.saving.not_confirmed(client_id)], failed)
        return RedirectResponse(f"/clients/{client_id}", status_code=303)

    def paper_of(paper_id: str, account=Depends(reader)):
        try:
            rows = found.find("papers", access.of(account), paper_id=paper_id)
        except records.Hidden:
            rows = []
        if not rows:
            raise NotFound(account)
        return rows[0]

    @app.get("/papers/{paper_id}")
    def paper(row=Depends(paper_of), account=Depends(reader)):
        note_down(account, "Opened a paper", row["client_id"], f"{row['type']}, {row['paper_id']}", groups=found.fields.paper_group(row["type"]))
        return as_file(row["file"], row["file"])

    @app.post("/papers/{paper_id}/original")
    def original_by_post(row=Depends(paper_of), original: str = Form(""), account=Depends(adder)):
        if original in ("Yes", "No") and original != row["original_by_post"]:
            parts.saving.changes.original_by_post(row, original, account, rules.stamp(clock()))
        return RedirectResponse(f"/clients/{row['client_id']}", status_code=303)

    return app


def everything(folder, keys=()):
    """The app with its real files. keys: of the other tools, for the link. Its own data goes into the folder given. The clients are copied the first time only."""
    folder.mkdir(parents=True, exist_ok=True)
    listed = fields.load()
    data = database.Database(folder / "crm.sqlite", listed)
    try:
        copying.copy_once(data)
    except copying.AlreadyCopied:
        pass
    staff_list = accounts.staff_list(STAFF)
    found = records.Records(data, listed, others.Others(listed), lambda: [row[1] for row in staff_list if row[2] in NEW_BUSINESS])
    staff, in_the_file = accounts.Accounts(folder / "accounts.sqlite"), list(staff_list)
    if staff.are_set_up():  # the Admin may have changed them since
        staff_list[:] = staff.as_list()
    asker = asking.Asker(found, Model(), [row[1] for row in staff_list])
    note_reader = notes.NoteReader(asker.model, asker.naming, data, listed)
    reader = reading.PaperReader(asker.model, data, note_reader)
    line = intake.Intake(data, reader, folder / "added")
    record = log.Log(data)
    saves = saving.Saving(data, listed, line, gate.Gate(data, record), changes.Changes(data, record))
    passes = passing.Passing(saves)

    def after_reading(number):
        saves.after_reading(number)
        passes.by_itself(number)
    line.after_reading = after_reading
    saves.person_of = lambda name: next((row[1] for row in staff_list if row[0] == name), f"The CRM, from the folder {name}" if name == intake.INCOMING else name)
    saves.team_leader = next(row[1] for row in staff_list if row[2] == contacts.TEAM_LEADER)
    looked_after = owners.Owners(data, record, staff_list)
    prepared, runs = support.Support(data, line, saves), testruns.TestRuns(folder / "test-runs", asker, in_the_file, reader, saves.failed_checks)
    parts = Parts(data, found, staff, staff_list, folder, asker, asking.Asked(data),
                 runs, line, saves, note_reader, prepared,
                 attention.Attention(found, saves.contacts, prepared, saves.pairs), attention.Lines(asker.model, asker.naming), orders.Orders(note_reader, data, saves), spreadsheet.Made(data),
                 passes, incoming.Incoming(line, folder / "incoming"), replies.Replies(asker, saves), record, link.Link(data, keys), looked_after, news.News(data, saves.contacts), section.Section(PORT), new_clients_link.NewClientsLink(data, saves, found, looked_after.next), updates.Updates(data), portal.Portal(data, saves, passes, note_reader, staff_list, folder), core_admin.CoreAdmin(data, saves, prepared, found.others))
    parts.replies.portal = parts.portal
    parts.final_test = final_test.FinalTest(parts)
    return parts


if __name__ == "__main__":
    import uvicorn

    other_keys = updates.take_keys()
    all_parts = everything(PROJECT / "app-data", link.take_keys())
    all_parts.intake.start()
    all_parts.incoming.start(all_parts.passing.again)
    all_parts.section.start()
    all_parts.portal.start()
    if link.name_of_key(link.CORE_ADMIN) in all_parts.link.keys:
        all_parts.core_admin.start()
    all_parts.updates.keys = other_keys
    all_parts.updates.start()
    uvicorn.run(create_app(all_parts), host="127.0.0.1", port=PORT)
