"""Shared by the tests: the whole app in a folder that is thrown away afterwards. The client copy is made once, and each test gets its own."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from app import copying, main, model, neighbours, section  # noqa: E402

_copy = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
_sheets, _read_sheet = {}, copying._read


def _read_once(file, sheet, columns):
    """The same client files are read for every test. A file that a test changed is read again."""
    key = str(file), file.stat().st_mtime_ns, file.stat().st_size, sheet, tuple(columns)
    if key not in _sheets:
        _sheets[key] = _read_sheet(file, sheet, columns)
    return [dict(row) for row in _sheets[key]]


copying._read = _read_once


def finished_copy():
    """An app folder with the 40 clients and no accounts yet."""
    folder = Path(_copy.name) / "copied"
    if not folder.exists():
        main.everything(folder)
    return folder


def with_accounts():
    """The same folder with all accounts, and their passwords. Making 21 scrambled passwords for each test would be slow."""
    folder = Path(_copy.name) / "with-accounts"
    if not folder.exists():
        shutil.copytree(finished_copy(), folder)
        with_accounts.passwords = make_accounts(main.create_app(main.everything(folder)))
    return folder / "accounts.sqlite", with_accounts.passwords


def make_accounts(app):
    page = TestClient(app).post("/set-up").text
    return dict(re.findall(r"<td>(\w+)</td><td>[^<]*</td><td><code>([^<]+)</code></td>", page))


class PretendSection(section.Section):
    """The part behind "New clients", as the CRM sees it. A test puts the answers in, and reads what was sent. away: it does not answer."""
    def __init__(self):
        super().__init__(8003)
        self.answers, self.sent, self.away, self.started, self.pages = {"tasks": {"tasks": []}}, [], False, set(), {}

    def start(self):
        raise AssertionError("No test starts the real part")

    def send(self, method, address, person=None, body=None, content_type=None, waits=0):
        self.sent.append((method, address, person, body, content_type))
        if self.away:
            raise section.NotReached
        if address in self.pages:
            return self.pages[address]
        what = address.removeprefix("/new-clients-link/")
        answer = self.answers.get(what)
        if what == "clients" and answer is None:
            answer = {"clients": [{"client_id": f"FW{number}", "can_be_undone": f"FW{number}" not in self.started} for number in (1016, *range(3001, 3040))]}
        if what.startswith("form/") and answer is None:
            answer = {"ready": True, "values": []}
        if what.startswith("copy/") and answer is None:
            answer = {"parts": []}
        return section.Reply(200 if answer is not None else 404, {"Content-Type": "application/json"}, json.dumps(answer).encode())


class AppTest(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.folder, self.now = Path(place.name) / "app-data", 1_000_000.0
        shutil.copytree(finished_copy(), self.folder)
        self.start()

    def start(self):
        """Starts the app. Called again, it is the same app after it was closed."""
        self.parts = main.everything(self.folder)
        self.parts.records.others.neighbours = {tool: PretendNeighbour() for tool in self.parts.records.others.neighbours}
        self.section = self.parts.section = PretendSection()
        self.inbox = self.folder.parent / "mailbox of the complaints agent"  # never the real one
        self.inbox.mkdir(exist_ok=True)
        self.parts.passing.inbox = lambda: self.inbox
        self.parts.staff.clock = lambda: self.now
        self.app = main.create_app(self.parts, clock=lambda: self.now)

    def browser(self):
        return TestClient(self.app)

    def set_up(self):
        """Passwords exist only while a test runs."""
        accounts, self.passwords = with_accounts()
        shutil.copyfile(accounts, self.folder / "accounts.sqlite")

    def sign_in(self, name):
        if not self.parts.staff.are_set_up():
            self.set_up()
        browser = self.browser()
        browser.post("/sign-in", data={"name": name, "password": self.passwords[name]})
        return browser

    def ask_and_search(self, browser, question, **sent):
        """A person asks, reads how the CRM understood it, and presses "Search" without a change. Gives the page with the answer. A fixed message comes at once."""
        page = browser.post("/ask", data={"question": question} | sent)
        address = f"{page.url.path}/search"
        return browser.post(address, data=boxes_of(page.text, address)) if f'action="{address}"' in page.text else page

    def one_click(self, number=None, who="teamleader", **typed):
        """A person opens an item in "Please check" and confirms it as it stands. number: the newest item when nothing is given. typed: what they change, with "_" for "|", such as note_complaint="Yes". Gives the page that follows."""
        number, browser = number or self.parts.intake.all()[0]["id"], self.sign_in(who)
        sent = boxes_of(browser.get(f"/added/{number}").text, f"/added/{number}/confirm")
        return browser.post(f"/added/{number}/confirm", data=sent | {name.replace("_", "|", 1): value for name, value in typed.items()})


class _Form(HTMLParser):
    """The boxes of the form that starts with this address, as a browser would send them."""
    def __init__(self, address):
        super().__init__()
        self.address, self.inside, self.sent, self.select, self.area = address, False, {}, None, None

    def handle_starttag(self, tag, given):
        one = dict(given)
        if self.select and self.sent[self.select] is None:
            self.sent[self.select] = ""  # the chosen option has no words
        if tag == "form":
            self.inside = one.get("action") == self.address
        elif self.inside and tag == "input" and one.get("name") and one.get("type") not in ("submit",) and (one.get("type") not in ("checkbox", "radio") or "checked" in one):
            self.sent[one["name"]] = one.get("value") or ""
        elif self.inside and tag == "select":
            self.select, self.sent[one["name"]] = one["name"], ""
        elif self.inside and tag == "option" and self.select and "selected" in one:
            self.sent[self.select] = None
        elif self.inside and tag == "textarea":
            self.area, self.sent[one["name"]] = one["name"], ""

    def handle_data(self, text):
        if self.select and self.sent[self.select] is None:
            self.sent[self.select] = text
        elif self.area:
            self.sent[self.area] += text

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False
        self.select, self.area = None if tag == "select" else self.select, None if tag == "textarea" else self.area


def boxes_of(page, address):
    form = _Form(address)
    form.feed(page)
    return form.sent


class PretendNeighbour:
    """Stands in for another tool. It gives what a test prepared, and otherwise the tool cannot be opened. It keeps what it was asked."""
    def __init__(self, reply=None):
        self.reply, self.asked = reply, []

    def ask(self, **asked):
        self.asked.append(asked)
        if self.reply is None:
            raise neighbours.NotOpen("complaints" if "level" in asked else "documents" if "question" in asked else "aml")
        return self.reply(**asked) if callable(self.reply) else self.reply


class PretendModel:
    """Stands in for the AI model. It gives the prepared replies, and keeps every text that the app sent.

    plans: {question: (part, search plan)}. A list of plans for one question is given one after the other.
    """
    def __init__(self, plans=None, sentence=None, stopped=False, rule="", lines=()):
        """rule: the general question about our rules. lines: the numbers of the records that help to judge."""
        self.rule, self.lines = rule, lines
        self.plans, self.sentence, self.stopped, self.sent, self.names = plans or {}, sentence, stopped, [], []

    @staticmethod
    def things(part, raw, entries):
        """What a model that reads the question as in this plan would choose from the list of what we hold."""
        names = [*(one["field"] for one in raw.get("filters", ())), *raw.get("show", ())]
        return raw.get("things") or [{"words": name, "entry": entry} for name in names for entry in (f"{part}: {name}", name) if entry in entries] or [{"words": part, "entry": part if part in entries else "Not held"}]

    def __call__(self, body):
        if self.stopped:
            raise model.ModelStopped("Ollama is not running")
        text = "\n".join(message["content"] for message in body["messages"])
        self.sent.append(text)
        self.names.append(body["model"])
        asked = body["format"]["properties"]
        if "answer" in asked:
            reply = {"answer": self.sentence(text) if callable(self.sentence) else self.sentence or "See the table."}
        elif "question" in asked:
            reply = {"question": self.rule}
        elif "records" in asked:
            reply = {"records": [one for one in self.lines if one in asked["records"]["items"]["enum"]]}
        else:
            question = next(q for q in sorted(self.plans, key=len, reverse=True) if q in text)
            prepared = self.plans[question]
            if isinstance(prepared, list):
                prepared = prepared.pop(0) if len(prepared) > 1 and "filters" in asked else prepared[0]
            part, raw = prepared
            reply = {"things": self.things(part, raw, asked["things"]["items"]["properties"]["entry"]["enum"]), "about": part, "name": raw["client"]} if "about" in asked else {k: v for k, v in raw.items() if k not in ("client", "things")}
        return {"message": {"content": json.dumps(reply)}}
