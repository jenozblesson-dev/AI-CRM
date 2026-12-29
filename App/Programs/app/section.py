"""The onboarding part behind the section "New clients": it is started here, its pages go through the CRM, and it is asked for its tasks and stages.

It is a program of its own that answers only this laptop. Two keys that are new at each start stand between the two programs. They are only in
memory, and never in a file, a page or the record. Who a person is says only the CRM: what the browser sends about it never goes on.
"""
import atexit
import http.client
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

from app import link
from app.model import settings
from app.neighbours import NotOpen

HERE = Path(__file__).resolve().parent.parent
PAGE_WAITS, QUESTION_WAITS = 30, 10  # seconds
STYLE = "/new-clients/static/new-clients.css"
PASSED_ON = ("Content-Type", "Content-Disposition", "Cache-Control", "Location")

# The part ends when the CRM is gone, also when the CRM was closed at once from outside: then the pipe between the two closes
ENDS_WITH_US = """import os, runpy, sys, threading
def wait():
    while os.read(0, 1):
        pass
    os._exit(0)
threading.Thread(target=wait, daemon=True).start()
runpy.run_module("app.section", run_name="__main__", alter_sys=True)
"""


class NotReached(Exception):
    """The part does not answer. Nothing is sent or opened until it is back, and the rest of the CRM works on."""


class NotThere(NotReached):
    """The part answers, and has nothing about this client."""


@dataclass
class Reply:
    status: int
    headers: dict
    body: bytes

    @property
    def is_page(self):
        return self.headers.get("Content-Type", "").startswith("text/html")

    @property
    def title(self):
        return unquote(self.headers.get("X-Section-Title", "")) or "New clients"

    @property
    def place(self):
        return self.headers.get("X-Section-Place", "New clients")


class Section:
    def __init__(self, own_port):
        self.key, self.crm_key = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.process, self.own_port, self.lock = None, own_port, threading.Lock()
        self.port = settings()["new_clients"]["port"]
        self.wanted = False  # True once the app has started the part

    def start(self):
        """Starts the part, and again when it stopped by itself. Without the folder of the part the section says that it cannot be reached."""
        with self.lock:
            self.wanted = True
            if self.process and self.process.poll() is None:
                return
            said = settings()["new_clients"]
            code = HERE / said["code"]
            if not (code / "app" / "section.py").exists():
                return
            if self._taken():
                logging.warning("New clients can't start: another program uses port %s", self.port)
                return
            own = [code / ".venv" / "Scripts" / "python.exe", code / ".venv" / "bin" / "python"] if not said["python"] else [HERE / said["python"]]
            python = next((str(file) for file in own if file.exists()), sys.executable)
            keys = {"NEW_CLIENTS_KEY": self.key, link.name_of_key(link.NEW_CLIENTS): self.crm_key, "NEW_CLIENTS_CRM": f"http://127.0.0.1:{self.own_port}", "NEW_CLIENTS_PORT": str(self.port)}
            if not self.process:
                atexit.register(self.stop)
            self.process = subprocess.Popen([python, "-c", ENDS_WITH_US], cwd=code, env=os.environ | keys, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _taken(self):
        with socket.socket() as line:
            line.settimeout(1)
            return line.connect_ex(("127.0.0.1", self.port)) == 0

    def _runs(self):
        return self.process is not None and self.process.poll() is None

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def send(self, method, address, person=None, body=None, content_type=None, waits=PAGE_WAITS):
        """address: with the question mark part. person: the sign-in name."""
        if self.wanted and not self._runs():
            self.start()
            if not self._runs():  # then something else may listen on the port, and it gets no key and no name
                raise NotReached
        headers = {"X-Section-Key": self.key} | ({"X-Person": person} if person else {}) | ({"Content-Type": content_type} if content_type else {})
        line = http.client.HTTPConnection("127.0.0.1", self.port, timeout=waits)
        try:
            line.request(method, address, body, headers)
            answer = line.getresponse()
            return Reply(answer.status, {name.title(): value for name, value in answer.getheaders()}, answer.read())
        except (OSError, http.client.HTTPException) as error:
            raise NotReached from error
        finally:
            line.close()

    # Questions. The CRM saves none of the answers

    def ask(self, what, person=None, sent=None):
        """The answer of /new-clients-link/ as Python values. NotReached for anything but 200."""
        reply = self.send("POST" if sent is not None else "GET", f"/new-clients-link/{what}", person, json.dumps(sent).encode() if sent is not None else None, "application/json" if sent is not None else None, QUESTION_WAITS)
        if reply.status == 404:
            raise NotThere
        try:
            found = json.loads(reply.body)
        except ValueError as error:
            raise NotReached from error
        if reply.status == 422 and sent is not None:
            return found
        if reply.status != 200:
            raise NotReached
        return found

    def tasks(self, person):
        """The items of "New clients" that wait for this person, or None when the part does not answer."""
        try:
            return self.ask("tasks", person)["tasks"]
        except (NotReached, KeyError):
            return None

    def practice(self):
        """False only when the part says that it uses the real checks and accounts."""
        try:
            return self.ask("ready").get("practice") is not False
        except NotReached:
            return True

    def stages(self, person):
        """{client: its application} as this person may see it. None when the part does not answer."""
        try:
            return {one["client_id"]: one for one in self.ask("clients", person)["clients"]}
        except (NotReached, KeyError):
            return None

    def can_be_undone(self, client, person):
        """Only until the checks of the application have started. None when the part does not answer, and then nothing is undone."""
        stages = self.stages(person)
        return None if stages is None else stages.get(client, {}).get("can_be_undone") is True

    def copy(self, client, person):
        """The application, for the one PDF of the Data Protection Officer. None when it has not started yet."""
        try:
            return self.ask(f"copy/{quote(client)}", person)
        except NotThere:
            return None

    def form(self, number, person, sent=None):
        """The rest of a scanned form that waits in "Please check", or what a person confirmed of it."""
        return self.ask(f"form/{number}", person, sent)


class Applications:
    """The applications for the Ask box, read at the moment of the question, as this person may see them."""
    def __init__(self, parts):
        self.parts = parts

    def ask(self, name):
        stages = self.parts.section.stages(name)
        if stages is None:
            raise NotOpen("applications")
        return [{"application_id": one.get("application_id"), "client_id": client, "status": one.get("status"), "received_on": one.get("received_on"), "missing": ". ".join(one.get("missing") or ()) or None} for client, one in stages.items() if one.get("application_id")]
