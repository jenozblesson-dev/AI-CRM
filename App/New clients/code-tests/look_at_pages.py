"""Opens every page in a real browser and checks its look (story 12, PAG-05). It needs Playwright with Chromium, and the app does not.

    python code-tests/look_at_pages.py <folder of the CRM> <folder for the pictures> [empty full later] [sign-in names]

The pages stand in the frame of the CRM. Its header and its menu are made here again, as in its pages.py, and its look comes from the folder given.

For each job it follows all links, on a laptop, on a phone and at the narrowest width, with the 26 practice applications, the 20 replies and one very long name,
and once with no application at all. On each page it checks:
- the Tab key reaches each link, button and box, and each one shows a clear outline
- each box has a name, each page one main heading, and no heading level is left out
- the contrast of all words is at least 4.5 to 1 (3 to 1 for large ones), and of the edges of boxes 3 to 1
- nothing is wider than the page, except a table that scrolls and has a name
- each button and box is at least 24 pixels high and wide
If color is the only sign of something is a question for a person, who looks at the pictures without color.
"""
import json
import os
import re
import socket
import sys
import threading
import time
from collections import Counter
from datetime import timedelta
from html import escape
from pathlib import Path
from urllib.parse import unquote

import httpx
import uvicorn
from helpers import AppTest, no_model
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from starlette.concurrency import run_in_threadpool

from app import fixedparts, reading, section, sets, steps

WIDTHS = {"laptop": (1280, 800), "phone": (390, 844), "narrow": (320, 640)}
JOBS = "newbusiness", "headnewbusiness", "service", "headcompliance", "mlro", "senioraml", "admin", "payments"
LONG = "Wilhelmina-Alexandrina Featherstonehaugh-Cholmondeley-Marjoribanks of Saint-Bartholomew-the-Great"
SAME = {"/new-clients/please-check/*": 20}  # pages of one kind for each job and width, otherwise 3
START, KEY = "/new-clients", "k" * 32
PLACES = [f"{START}/{one}" for one in ("please-check", "messages", "done-by-the-ai", "record", "tests", "tests/copy")]
ALSO = [f"{START}/nothing-here", f"{START}/applications/AP-9999"]  # what a page says when there is nothing, or when a job may not open it

CHECKS = r"""() => {
  const found = [], say = (what, el) => found.push(what + (el ? ': ' + (el.outerHTML || '').replace(/\s+/g, ' ').slice(0, 110) : ''));
  const seen = el => { const r = el.getBoundingClientRect(), s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && el.checkVisibility(); };
  const rgb = words => { const n = words.match(/[\d.]+/g).map(Number); return n.length < 4 ? [...n, 1] : n; };
  const light = c => { const [r, g, b] = c.map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
  const contrast = (a, b) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
  const behind = el => { for (; el; el = el.parentElement) { const c = rgb(getComputedStyle(el).backgroundColor); if (c[3] > 0) return c; } return [255, 255, 255]; };
  if (document.documentElement.scrollWidth > innerWidth) {
    const wide = [...document.querySelectorAll('main *, header *, nav *')].find(el => seen(el) && el.getBoundingClientRect().right > innerWidth + 1 && !el.closest('.wide'));
    say('The page is wider than the window', wide || document.body);
  }
  for (const el of document.querySelectorAll('.wide')) if (el.scrollWidth > el.clientWidth && !(el.tabIndex === 0 && el.getAttribute('aria-label'))) say('A table scrolls and has no name or cannot be reached', el.querySelector('th'));
  if (document.querySelectorAll('h1').length !== 1) say('Not one main heading');
  if (!document.title || !document.documentElement.lang) say('No title or no language');
  let level = 0;
  for (const el of document.querySelectorAll('h1,h2,h3,h4')) { const now = +el.tagName[1]; if (now > level + 1) say('A heading level is left out', el); level = now; }
  const words = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (words.nextNode()) {
    const el = words.currentNode.parentElement;
    if (!words.currentNode.data.trim() || !seen(el) || el.closest('.skip')) continue;
    const s = getComputedStyle(el), size = parseFloat(s.fontSize), large = size >= 24 || size >= 18.66 && s.fontWeight >= 700, ratio = contrast(rgb(s.color), behind(el));
    if (ratio < (large ? 3 : 4.5)) say('Contrast ' + ratio.toFixed(1), el);
  }
  for (const el of document.querySelectorAll('input:not([type=hidden]),select,textarea,button,summary,a[href]')) {
    if (!seen(el) || el.closest('.skip')) continue;
    const box = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName), r = el.getBoundingClientRect();
    if (box ? !(el.labels?.length && [...el.labels].some(one => one.textContent.trim()) || el.getAttribute('aria-label')) : !el.textContent.trim() && !el.getAttribute('aria-label')) say('No name', el);
    if (box && !/radio|checkbox/.test(el.type) && contrast(rgb(getComputedStyle(el).borderTopColor), behind(el.parentElement)) < 3) say('The edge of a box is too light', el);
    const label = box && el.labels?.[0]?.getBoundingClientRect(), high = Math.max(r.height, label ? label.height : 0), wide = Math.max(r.width, label ? label.width : 0);
    if (el.tagName !== 'A' && (high < 24 || wide < 24)) say('Smaller than 24 pixels', el);
  }
  const ids = [...document.querySelectorAll('[id]')].map(el => el.id);
  if (new Set(ids).size < ids.length) say('The same id twice');
  return found;
}"""

# What the Tab key must reach. Of a group of round buttons it reaches one, and the arrow keys the others
TO_REACH = r"""() => {
  const groups = new Set(), found = [];
  for (const el of document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex="0"]')) {
    if (!el.checkVisibility() || el.disabled) continue;
    if (el.type === 'radio') { const group = el.name + [...document.forms].indexOf(el.form); if (groups.has(group)) continue; groups.add(group); el.dataset.group = group; }
    found.push(el);
  }
  window.toReach = found; window.reached = new Set(); window.last = -1; document.activeElement.blur(); window.scrollTo(0, 0);
  return found.length + 3 * found.filter(el => /date|time/.test(el.type)).length;
}"""
AFTER_TAB = r"""() => {
  const el = document.activeElement;
  if (!el || el === document.body) return 'out';
  const place = toReach.findIndex(one => one === el || one.type === 'radio' && one.name === el.name && one.form === el.form);
  if (place === window.last) return '';  // a box for a date or a time has more than one part
  window.last = place;
  if (reached.has(place)) return 'out';
  reached.add(place);
  const s = getComputedStyle(el), r = el.getBoundingClientRect();
  if (s.outlineStyle === 'none' || parseFloat(s.outlineWidth) < 2) return 'No outline: ' + el.outerHTML.slice(0, 110);
  if (r.bottom < 0 || r.top > innerHeight) return 'Reached outside the window: ' + el.outerHTML.slice(0, 110);
  return '';
}"""
NOT_REACHED = "() => toReach.filter((_, place) => !reached.has(place)).map(el => el.outerHTML.slice(0, 110))"


class Demo(AppTest):
    def runTest(self):
        """Not a test."""

    def fill(self, comes_later=None):
        """The 26 applications (without PA-05 when it comes later), one with a very long name, and the 20 replies on their days."""
        copy = fixedparts.Copy(self.folder / "x", lambda folder: self.parts, sets.PRACTICE, [f"PA-{number:02d}" for number in range(1, 27) if number != comes_later])
        self.model = self.parts.ask
        record = self.parts.crm.client("FW3014")
        self.parts.crm.change("FW3014", client=record["client"] | {"client_name": LONG}, people=[record["people"][0] | {"full_name": LONG}, *record["people"][1:]])
        copy.go_on()
        copy.confirm_the_scans()
        letters = sets.practice_replies()
        while copy.today < max(one["day"] for one in letters):
            copy.today += timedelta(1)
            for one in letters:
                if one["day"] == copy.today:
                    copy.arrives(one)
            copy.go_on()
        runs = self.parts.runs
        runs.run_checks = lambda: {"checks": {f"G{number}": [2, 2] for number in range(3, 82)}, "files": {}}
        runs.ask = lambda messages, schema: json.dumps({"changes": []} if "changes" in schema["required"] else {"section": None, "line": "", "answer": None})
        runs.start("checks")
        time.sleep(1.1)
        runs.start("prepared")
        steps.run_once(self.parts)


    def a_month_later(self):
        """Questions wait for a long time, and the AI model is stopped while a new form comes in."""
        day = self.parts.today() + timedelta(31)
        self.parts.today, self.parts.ask, self.parts.read = lambda: day, no_model, lambda *given: reading.read_form(*given)
        self.add_practice_client(5)
        steps.run_once(self.parts)


def kind(address):
    """Pages that differ only in a number are of one kind."""
    return re.sub(r"\?[^ ]*", "", re.sub(r"/[^/? <>\"]*\d[^/? <>\"]*", "/*", address))


def frame(behind, crm):
    """A small CRM: a cookie names the person, and it puts its frame around the page."""
    app, look_of_crm = FastAPI(), Path(crm) / "app" / "static"

    @app.get("/static/{name}")
    def look_file(name: str):
        return FileResponse(look_of_crm / name)

    @app.api_route("/{rest:path}", methods=["GET", "POST"])
    async def passed_on(request: Request):
        name = request.cookies.get("name", "")
        given = await run_in_threadpool(TestClient(behind, follow_redirects=False).request, request.method, str(request.url.path), params=request.query_params, headers={"X-Section-Key": KEY, "X-Person": name}, content=await request.body())
        if "x-section-title" not in given.headers:
            return Response(given.content, given.status_code, {key: given.headers[key] for key in ("content-type", "location", "content-disposition") if key in given.headers})
        title, place = unquote(given.headers["x-section-title"]), given.headers["x-section-place"]
        menu = "".join(f'<a href="{address}"{" aria-current=page" if line == place else ""}>{line}</a>' for line, address in (("Home", "/"), ("New clients", START), ("Please check", "/check"), ("Added by the AI", "/by-ai"), ("Record", "/record"), ("Tests", "/tests")))
        return HTMLResponse(f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title><link rel="stylesheet" href="/static/base.css"><link rel="stylesheet" href="/static/staff.css"><link rel="stylesheet" href="/static/crm.css"><link rel="stylesheet" href="/new-clients/static/new-clients.css"><script src="/static/staff.js" defer></script><script src="/static/frame.js" defer></script></head><body>
<a class="skip" href="#main">Go to the content</a>
<header><a class="brand" href="/"><span class="logo"></span><span><strong>Fernhaven Wealth</strong><span>CRM</span></span></a><div class="who">{escape(name)}</div><button id="open" type="button" aria-expanded="false" aria-controls="pages">Menu</button></header>
<div class="desk"><nav class="menu" id="pages" aria-label="Pages">{menu}</nav>
<main id="main" tabindex="-1">{given.text}</main></div></body></html>''', given.status_code)

    return app


def look(browser, base, name, width, pictures, state):
    """Follows all links of one job. Gives ({kind of page: number opened}, [problem])."""
    wide, tall = WIDTHS[width]
    context = browser.new_context(viewport={"width": wide, "height": tall}, reduced_motion="reduce", device_scale_factor=1)
    context.add_cookies([{"name": "name", "value": name, "url": base}])
    page, opened, problems, drawn = context.new_page(), {}, [], set()
    refused = httpx.get(base + START, cookies={"name": name}).status_code == 403
    first = [START, *ALSO] if refused else [START, *PLACES, *ALSO]
    waiting, known = list(first), set(first)
    while waiting:
        address = waiting.pop(0)
        if opened.get(kind(address), 0) >= SAME.get(kind(address), 3):
            continue
        answer = page.goto(base + address)
        opened[kind(address)] = opened.get(kind(address), 0) + 1
        if answer.status != 200 and address not in ALSO and not (refused or address in PLACES and answer.status == 404):
            problems.append(f"{address} answers {answer.status}")
        where = f"{state} {name} {width} {address}"
        problems += [f"{where} {one}" for one in page.evaluate(CHECKS)]
        if kind(address) not in drawn and (address not in ALSO or address == ALSO[0]):
            drawn.add(kind(address))
            page.screenshot(path=pictures / f"{state}-{name}-{width}{kind(address).replace('/', '_').replace('*', 'x')}.png", full_page=True)
        for _ in range(page.evaluate(TO_REACH) + 2):
            page.keyboard.press("Tab")
            said = page.evaluate(AFTER_TAB)
            if said == "out":
                break
            if said:
                problems.append(f"{where} {said}")
        problems += [f"{where} Not reached with the Tab key: {one}" for one in page.evaluate(NOT_REACHED)]
        for link in page.evaluate("[...document.querySelectorAll('a[href^=\"/\"]')].filter(a => !a.hasAttribute('download')).map(a => a.getAttribute('href'))"):
            if link.startswith(START) and link not in known and not re.search(r"/(form|paper|picture|letter)$|\.pdf|/static", link):
                known.add(link)
                waiting.append(link)
    context.close()
    return opened, problems


def main(crm, pictures, chosen=()):
    pictures.mkdir(parents=True, exist_ok=True)
    problems, pages = [], 0
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=os.environ.get("CHROMIUM"))  # CHROMIUM: another one than that of Playwright
        for state in [one for one in chosen if one not in JOBS] or ("empty", "full", "later"):
            demo = Demo()
            demo.setUp()
            if state in ("full", "later"):
                demo.fill(comes_later=5 if state == "later" else None)
                if state == "later":
                    demo.a_month_later()
            else:
                demo.parts.crm.change("FW1016", client=demo.parts.crm.client("FW1016")["client"] | {"status": "Active"})  # nobody is new
            with socket.socket() as free:
                free.bind(("127.0.0.1", 0))
                port = free.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(frame(section.create(KEY, demo.parts), crm), port=port, log_level="error"))
            threading.Thread(target=server.run, daemon=True).start()
            while not server.started:
                time.sleep(0.05)
            for name in [one for one in chosen if one in JOBS] or JOBS:
                for width in WIDTHS:
                    opened, found = look(browser, f"http://127.0.0.1:{port}", name, width, pictures, state)
                    pages += sum(opened.values())
                    problems += found
                print(state, name, opened, flush=True)
            server.should_exit = True
            demo.doCleanups()
        browser.close()
    print(f"{pages} pages opened, {len(problems)} problems")
    return [f"{number} times: {one}" for one, number in Counter(kind(one) for one in problems).most_common()]


if __name__ == "__main__":
    print("\n".join(main(sys.argv[1], Path(sys.argv[2]), sys.argv[3:])))
