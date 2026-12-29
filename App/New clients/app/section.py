"""The program behind the section "New clients" of the CRM (tool 4). It has no sign-in and no page frame of its own.

The CRM signs people in, names the person for each page, and puts its header and its menu around what comes back. It proves itself with a key that it
makes new at each start and gives to this program in NEW_CLIENTS_KEY. The key is never saved. The job of the person is checked here again.
The exact link stands in the plan of the section, part 10. Start: python -m app.section
"""
import hmac
import json
import mimetypes
import os
import re
import sys
import threading
from html import unescape
from urllib.parse import quote

import uvicorn
from fastapi.responses import PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool

from app import adminlink, aml, crmlink, files, main, pages, policy

AT, ASKED, LOOK = "/new-clients", "/new-clients-link", "/new-clients/static/"
KEY_NAME, SHORTEST_KEY = "NEW_CLIENTS_KEY", 20
HOST, PORT, PORT_NAME = "127.0.0.1", 8004, "NEW_CLIENTS_PORT"  # the CRM can give another port, when 8004 is taken
FOLDER = main.PROJECT / "app-data"
LOCKED = main.LOCKED
NOT_A_PAGE = AT + "/link", AT + "/reserved-entries"  # the second one belongs to the section "AML reviews", and is read there when the two are joined
_ADDRESS = re.compile(r'((?:href|action|src)=")/')  # what people typed is escaped, so it has no such quote
_FACTS = re.compile(r'<div class="new-clients" data-title="([^"]*)" data-place="([^"]*)">')


def _in_the_section(answer, body):
    """The page with all its addresses under /new-clients, and its title and its line in the menu as headers. An address with crm: in front is a page of the CRM."""
    html = body.decode("utf-8")
    title, place = map(unescape, _FACTS.search(html).groups())
    answer["x-section-title"], answer["x-section-place"] = quote(title), place
    html = _FACTS.sub('<div class="new-clients">', html, count=1)
    return _ADDRESS.sub(rf"\1{AT}/", html).replace('="crm:/', '="/').encode("utf-8")


def _the_look(path):
    file = pages.STATIC / path.removeprefix(LOOK)
    if file.parent != pages.STATIC or not file.is_file():
        return PlainTextResponse("", 404)
    return Response(files.read(file, files.LOOK), media_type=mimetypes.guess_type(file.name)[0])


def create(key, parts):
    app = main.create_app(parts)

    @app.middleware("http")
    async def section(request, call_next):
        path = request.url.path
        if not hmac.compare_digest(request.headers.get("X-Section-Key", "").encode("latin-1"), key.encode("latin-1")):
            answer = PlainTextResponse(LOCKED, 403)
        elif path.startswith(LOOK):
            answer = await run_in_threadpool(_the_look, path)
        elif path.startswith(f"{ASKED}/"):
            answer = await _asked(request, call_next, path.removeprefix(ASKED))
        elif path != AT and not path.startswith(f"{AT}/") or path.startswith(NOT_A_PAGE):
            answer = PlainTextResponse("", 404)
        else:
            answer = await _page(request, call_next, path.removeprefix(AT) or "/")
        answer.headers["Cache-Control"], answer.headers["X-Content-Type-Options"] = "no-store", "nosniff"
        return answer

    return app


def _go_to(request, inside):
    request.scope["path"], request.scope["raw_path"] = inside, inside.encode()


async def _asked(request, call_next, what):
    """An answer for a page of the CRM, as JSON. The addresses in it lead into the section, or to a page of the CRM."""
    _go_to(request, f"/link{what}")
    given = await call_next(request)
    body = b"".join([part async for part in given.body_iterator])
    if not given.headers.get("content-type", "").startswith("application/json"):
        return PlainTextResponse(LOCKED if given.status_code == 403 else "", given.status_code)
    if what.startswith("/form/") and request.method == "GET" and given.status_code == 200:
        found = json.loads(body)
        body = json.dumps(found | {"values": [one | {"picture": one["picture"] and AT + one["picture"]} for one in found["values"]]}).encode()
    if what == "/tasks" and given.status_code == 200:
        body = json.dumps({"tasks": [one | {"address": _address(one["address"])} for one in json.loads(body)["tasks"]]}).encode()
    return Response(body, given.status_code, media_type="application/json")


def _address(inside):
    return inside.removeprefix("crm:") if inside.startswith("crm:") else AT + inside if inside else ""


async def _page(request, call_next, inside):
    _go_to(request, inside)
    given = await call_next(request)
    headers = {name: value for name, value in given.headers.items() if name != "content-length"}
    if headers.get("location", "").startswith("/"):
        headers["location"] = AT + headers["location"].removesuffix("/") if headers["location"] == "/" else AT + headers["location"]
    body = b"".join([part async for part in given.body_iterator])
    if headers.get("content-type", "").startswith("text/html"):
        body = _in_the_section(headers, body)
    return Response(body, given.status_code, headers)


def _port():
    given = os.environ.get(PORT_NAME, f"{PORT}")
    if not re.fullmatch(r"[0-9]{4,5}", given) or not 1024 <= int(given) <= 65535:
        sys.exit(f"{PORT_NAME} is the number of a port, such as {PORT}.")
    return int(given)


def serve():
    key = os.environ.pop(KEY_NAME, "")
    if len(key) < SHORTEST_KEY:
        sys.exit(f"This program is started by the CRM, which gives it a key in {KEY_NAME}.")
    port = _port()
    parts = main.everything(FOLDER, crmlink.from_the_environment(), adminlink.from_the_environment() or (aml.SaysYes(file=FOLDER / "aml-stand-in.json"), policy.StandIn(FOLDER / "policy-stand-in.json")))
    threading.Thread(target=main.keep_going, args=[parts], daemon=True).start()
    uvicorn.run(create(key, parts), host=HOST, port=port, log_level="warning")


if __name__ == "__main__":
    serve()
