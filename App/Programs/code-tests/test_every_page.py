"""S9 of change-new-clients.md: every page, search, count and spreadsheet, with every sign-in that may not see a whole possible client.

The hidden details of Rowan Ackerley get values that stand nowhere else. Then each person opens every page that a link leads to, and asks for every detail.
"""
import json
import re
import unittest
from html import unescape

from helpers import AppTest, PretendModel, PretendNeighbour
from right_plans import plan

from app import access, possible
from app.records import Hidden

ROWAN = "FW1016"
HIDDEN = "Zqx"  # stands in every hidden text
AMOUNT = 7654321
LEAVE = re.compile(r"/clients/(?!FW1016)|/one-person/|/sign-out|/static/|/papers/(?!D9)|\?.*(page|start)=|/records/clients/(?!FW1016)")
AML_WORDS = re.compile(r"With the AML team|Being checked|Phone the AML team|" + HIDDEN, re.I)


class EveryPage(AppTest):
    def setUp(self):
        super().setUp()
        self.set_up()
        self.parts.records.others.neighbours["complaints"] = PretendNeighbour([])
        self.parts.asker.model.send = PretendModel()
        listed = self.parts.database.fields.parts
        with self.parts.database.change() as db:
            for part, own in (("clients", None), ("people", None)):
                for key, field in listed[part].fields.items():
                    if key not in possible.SHOWN[part] and field.kind in ("text", "money", "number"):
                        db.execute(f'UPDATE "{part}" SET "{key}" = ? WHERE client_id = ?', (AMOUNT if field.kind != "text" else f"{HIDDEN} {key}", ROWAN))
            add = self.parts.database.add_inside
            add(db, "papers", paper_id="D901", client_id=ROWAN, type="Passport", file=f"{HIDDEN}.pdf", original_by_post="No")
            add(db, "contacts", contact_id="H901", client_id=ROWAN, date="2027-01-04", how="Email", direction="From client", what_was_said=f"{HIDDEN} words of the client", reason="Other", written_by="Incoming post")
            add(db, "contacts", contact_id="H902", client_id=ROWAN, date="2027-01-04", what_was_said=f"{HIDDEN} words of an email that waits", written_by="Incoming post", of_item=self._email(db))
            add(db, "tasks", task_id="K901", client_id=ROWAN, what=f"{HIDDEN} task", owner="New Business", due="2027-01-04", status="Open", came_from=f"{HIDDEN} file")
            add(db, "ai_saves", save_id="B901", tool="CRM", saved_on="2027-01-04T09:00:00", what_was_done=f"{HIDDEN} filed", client_id=ROWAN, from_what=f"{HIDDEN} from", second_check="Not needed")
            add(db, "suggestions", client_id=ROWAN, about=f"{HIDDEN} about", detail="Product", suggested=f"{HIDDEN} suggested", decided="Taken", decided_by="Gethin Rowe")
        self.parts.log.add({"person": "Gethin Rowe"}, "Changed a detail", ROWAN, f"{HIDDEN} details", "2027-01-04T09:00:00", None, f"{HIDDEN} old", f"{HIDDEN} new", "")
        self.section.answers["clients"] = {"clients": [{"client_id": ROWAN, "application_id": "AP-0001", "status": "Being checked", "received_on": "2027-01-04", "missing": None, "can_be_undone": False}]}

    def _email(self, db):
        reading = {"type": "Letter", "type_by_rule": "Letter", "is_picture": False, "values": [], "client": {"client": ROWAN}, "order": "", "bank_details": False,
                   "note": {"how": "Email", "direction": "From client", "reason": "Other", "what_was_said": f"{HIDDEN} said", "tasks": [], "complaint": False, "complaint_doubt": "", "danger": False, "support": None, "problem": "", "called_back": False, "for_client": None, "text": f"{HIDDEN} text"}}
        return db.execute("INSERT INTO added (name, file, print, who, added_at, state, reading, client_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (f"{HIDDEN}.eml", f"{HIDDEN}.eml", "x", "newbusiness", "2027-01-04T09:00:00", "Please check", json.dumps(reading), ROWAN)).lastrowid

    def others(self):
        return [name for name, *_ in self.parts.staff_list if (account := self.parts.staff.get(name)) and access.of(account).possible != "all"]

    def clean(self, answer, name, where):
        text = unescape(answer.text) if "text" in answer.headers.get("content-type", "text") or "json" in answer.headers.get("content-type", "") else ""
        found = AML_WORDS.search(text) or re.search("7,?654,?321", text)
        self.assertFalse(found, (name, where, text[max(0, found.start() - 200):found.end() + 60] if found else ""))
        return text

    def test_every_page_that_a_link_leads_to(self):
        seen = set()
        for name in self.others():
            job = self.parts.staff.get(name)["job"]
            if job in seen:
                continue
            seen.add(job)
            browser, wait, done = self.sign_in(name), ["/", f"/clients/{ROWAN}", f"/clients/{ROWAN}/summary", f"/find?find={HIDDEN}", "/find?find=Rowan", "/clients?find=Rowan", f"/clients?find={HIDDEN}", "/papers/D901", "/added/1", "/added/1/file",
                                                       "/records/papers/D901", "/records/tasks/K901", "/records/contacts/H901", "/records/contacts/H902", "/records/clients/FW1016", "/tasks?view=all", "/by-ai", "/record?client=FW1016", "/new-clients/new"], set()
            while wait:
                address = wait.pop()
                if address in done or LEAVE.search(address) or len(done) > 90:
                    continue
                done.add(address)
                text = self.clean(browser.get(address), name, address)
                wait += [unescape(link) for link in re.findall(r'href="(/[^"#]*)', text)]
            self.assertGreater(len(done), 15, name)

    def test_every_list_and_every_detail_as_a_search(self):
        for name in self.others():
            may = access.of(self.parts.staff.get(name))
            for part, listed in self.parts.records.fields.everything().items():
                if part in ("aml", "documents", "connections", "complaints"):
                    continue
                try:
                    rows = self.parts.records.find(part, may, **({"client_id": ROWAN} if "client_id" in listed.fields else {}))
                except Hidden:
                    continue
                said = json.dumps([{key: str(value) for key, value in row.items()} for row in rows if row.get("client_id") == ROWAN], ensure_ascii=False)
                self.assertNotRegex(said, f"{HIDDEN}|7654321|Being checked", (name, part))
                if may.possible == "nothing":
                    self.assertFalse([row for row in rows if row.get("client_id") == ROWAN], (name, part))

    def test_answers_counts_and_spreadsheets(self):
        fields_of = self.parts.database.fields.parts["clients"].fields
        questions = {"What do we hold about every client?": plan("Client", show=[fields_of[key].name for key in ("product", "client_type", "amount", "source_of_wealth") if key in fields_of]),
                     "What is the sum of all amounts?": plan("Client", do="Total", of="Amount"),
                     "Which contacts do we have with FW1016?": plan("Contact", client=ROWAN),
                     "Which papers do we have?": plan("Paper"),
                     "Which applications do we have?": plan("Application"),
                     "How many clients have a source of wealth?": plan("Client", ("Source of wealth", "contains", HIDDEN), do="Count")}
        self.parts.asker.model.send = PretendModel(questions, sentence="")
        for name in ("service", "teamleader", "headcompliance", "payments"):
            browser = self.sign_in(name)
            for question in questions:
                page = self.ask_and_search(browser, question)
                self.clean(page, name, question)
                for address in re.findall(r'action="(/answers/\d+/spreadsheet)"', page.text):
                    file = browser.post(address)
                    self.assertNotIn(HIDDEN.encode(), file.content, (name, question))


if __name__ == "__main__":
    unittest.main()
