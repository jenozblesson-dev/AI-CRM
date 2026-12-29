"""The new pages: PAG-01 to PAG-08 in change-new-pages.md, the search bar and the list of clients. The AI model is a pretend one."""
import io
import re
import unittest
from html import unescape

import openpyxl
from helpers import AppTest
from right_notes import NOTES, RightNotes

from app import access
from app.texts import say

ELLIS, FARAH = "Ellis Marchbank", "Farah Linton"


class NewPagesTest(AppTest):
    def clients_in(self, page):
        return set(re.findall(r'<strong>[^<]+</strong></a></span></td><td data-name="Client ID"><span>(FW\d+)', page))

    def open(self, who, address, **asked):
        return unescape(self.sign_in(who).get(address, params=asked).text)

    # The search bar

    def test_names_come_while_a_person_types(self):
        page = self.sign_in("service").get("/find", params={"words": "strath"}).text
        self.assertEqual(re.findall(r'href="/clients/(FW\d+)"', page), ["FW1017"])
        self.assertEqual(self.sign_in("service").get("/find", params={"words": " "}).text, "")
        self.assertEqual(self.sign_in("dpo").get("/find", params={"words": "a"}).text, "")  # one person at a time, and never a list
        self.assertIn("FW1017", self.sign_in("dpo").get("/find", params={"words": "strathdee"}).text)
        self.assertEqual(self.sign_in("marketing").get("/find", params={"words": "strathdee"}).status_code, 403)

    def test_a_whole_name_goes_to_the_client_without_the_ai(self):
        browser = self.sign_in("service")
        for words in ("Colin Strathdee", "fw1017", " 07700  900117"):
            answer = browser.post("/ask", data={"question": words}, follow_redirects=False)
            self.assertEqual(answer.headers["location"], "/clients/FW1017", words)

    # Clients

    def test_views_and_filters_show_only_what_fits(self):
        self.assertEqual(self.clients_in(self.open("service", "/clients", view="call-back")), {"FW1001", "FW1017"})
        self.assertNotIn("FW1016", self.clients_in(self.open("service", "/clients")))  # a possible client, under "New clients"
        trusts = {row["client_id"] for row in self.parts.database.rows("clients") if row["client_type"] == "Trust"}
        self.assertEqual(self.clients_in(self.open("service", "/clients", client_type="Trust")), trusts)
        page = self.open("service", "/clients", client_type="Trust", country="Nowhere")
        self.assertIn(say("no_record_fits"), page)

    def test_a_view_needs_the_access_behind_it(self):
        page = self.open("payments", "/clients", view="support")
        self.assertNotIn("Asked for support", page)
        self.assertEqual(len(self.clients_in(page)), 39)  # not a view of this person, so the list of all

    def test_the_list_is_sorted_both_ways(self):
        names = [re.findall(r'<strong>([^<]+)</strong></a></span>', self.open("service", "/clients", sort=key)) for key in ("client_name", "-client_name")]
        self.assertEqual(names[0], sorted(names[0], key=str.lower))
        self.assertEqual(names[1], sorted(names[0], key=str.lower, reverse=True))

    def test_the_spreadsheet_holds_the_list_on_the_screen(self):
        answer = self.sign_in("service").post("/clients/spreadsheet", data={"client_type": "Trust", "sort": "client_name"})
        rows = list(openpyxl.load_workbook(io.BytesIO(answer.content)).active.iter_rows(values_only=True))
        start = next(n for n, row in enumerate(rows) if row[0] == "Client name")
        self.assertEqual({row[1] for row in rows[start + 1:]}, self.clients_in(self.open("service", "/clients", client_type="Trust")))
        self.assertIn("Trust", self.parts.spreadsheets.all(False)[0]["question"])
        for who in ("dpo", "marketing"):
            self.assertIn(self.sign_in(who).post("/clients/spreadsheet").status_code, (403, 404), who)

    # PAG-01

    def test_every_client_has_an_adviser_from_the_start(self):
        owners = [row["looked_after_by"] for row in self.parts.database.rows("clients")]
        self.assertEqual((owners.count(FARAH), owners.count(ELLIS), owners.count(None)), (20, 19, 1))

    def test_only_the_team_leader_gives_a_client_to_somebody_else(self):
        self.assertIn("FW1017", self.clients_in(self.open("service", "/clients", view="mine")))
        refused = self.sign_in("service").post("/clients/FW1017/adviser", data={"adviser": ELLIS})
        self.assertEqual(refused.status_code, 404)
        self.assertNotIn("/clients/FW1017/adviser", self.open("service", "/clients/FW1017"))
        leader = self.sign_in("teamleader")
        self.assertEqual(leader.post("/clients/FW1017/adviser", data={"adviser": "Somebody"}).status_code, 404)
        leader.post("/clients/FW1017/adviser", data={"adviser": ELLIS})
        self.assertIn("FW1017", self.clients_in(self.open("newjoiner", "/clients", view="mine")))
        self.assertNotIn("FW1017", self.clients_in(self.open("service", "/clients", view="mine")))
        line = self.parts.log.all()
        self.assertIn(("Client given to an adviser", "FW1017", FARAH, ELLIS), [(one["what"], one["client_id"], one["old"], one["new"]) for one in line])

    # PAG-03 and PAG-04

    def test_the_overview_starts_with_the_missed_call_back(self):
        page = self.open("service", "/clients/FW1001")
        overview = page.partition('id="overview"')[2].partition('id="activities"')[0]
        self.assertLess(overview.index("Before you call"), overview.index("Coming up"))
        self.assertIn('href="/records/contacts/H066"', overview.partition("Coming up")[0])
        held = {row["contact_id"] for row in self.parts.database.rows("contacts") if row["client_id"] == "FW1001"}
        self.assertEqual(set(re.findall(r'href="/records/contacts/(H\d+)"', page.partition('id="activities"')[2].partition("<aside")[0])), held)

    def test_coming_up_has_the_earliest_task_first_and_says_late(self):
        browser = self.sign_in("service")
        for what, due in (("Second", "8 January 2027"), ("First", "5 January 2027")):
            browser.post("/tasks", data={"client": "FW1017", "what": what, "due": due})
        with self.parts.database.change() as db:
            db.execute("UPDATE tasks SET due = '2026-12-30' WHERE what = 'Second'")
        box = unescape(browser.get("/clients/FW1017").text).partition("<h2>Coming up</h2>")[2].partition("</section>")[0]
        self.assertLess(box.index("Second"), box.index("First"))
        self.assertIn("Late", box.partition("First")[0])
        self.assertNotIn("Late", box.partition("First")[2])
        number = next(row["task_id"] for row in self.parts.database.rows("tasks") if row["what"] == "First")
        self.assertEqual(browser.post(f"/tasks/{number}", data={"do": "done", "back": "FW1017"}, follow_redirects=False).headers["location"], "/clients/FW1017")

    # PAG-05

    def test_one_entry_is_pinned_at_a_time(self):
        browser = self.sign_in("service")
        pinned = lambda who="service": re.findall(r'href="/records/contacts/(H\d+)"', self.open(who, "/clients/FW1017").partition("<h2>Pinned</h2>")[2].partition("</section>")[0])  # noqa: E731
        for contact in ("H056", "H058"):
            browser.post("/clients/FW1017/pin", data={"contact": contact})
            self.assertEqual(pinned(), [contact])
        self.assertEqual(self.sign_in("newjoiner").post("/clients/FW1017/pin", data={"contact": "H066"}).status_code, 404)  # of another client
        self.assertEqual(self.sign_in("payments").post("/clients/FW1017/pin", data={"contact": "H056"}).status_code, 404)
        for who in self.passwords:
            account = self.parts.staff.get(who)  # nothing for an account that is closed
            if account and "A" in (may := access.of(account).groups) and "B" not in may:
                self.assertNotIn("Pinned", self.open(who, "/clients/FW1017"), who)
        browser.post("/clients/FW1017/pin", data={"contact": ""})
        self.assertEqual(pinned(), [])

    # PAG-06

    def meet(self, who="service", day="2026-12-30", **more):
        self.parts.asker.model.send = RightNotes()
        return self.sign_in(who).post("/meetings", data={"client": "FW1017", "day": day, "text": self.text} | more)

    text = NOTES["N01"]["Text"]

    def test_a_meeting_waits_for_a_person_and_then_stands_on_its_day(self):
        self.meet()
        kept = self.parts.database.rows("contacts")[-1]
        self.assertEqual((kept["how"], kept["date"], kept["what_was_said"]), (None, "2026-12-30", self.text))
        self.one_click(who="service", note_complaint="No")
        row = self.parts.database.rows("contacts")[-1]
        self.assertEqual((row["contact_id"], row["how"], row["date"], row["client_id"]), (kept["contact_id"], "Meeting", "2026-12-30", "FW1017"))
        self.assertIn("<strong>Meeting</strong>", self.open("service", "/clients/FW1017"))

    def test_a_meeting_needs_words_and_a_day_that_is_not_after_today(self):
        before = len(self.parts.database.rows("contacts"))
        for more in ({"day": "2027-01-05"}, {"day": ""}, {"text": " "}):
            page = self.sign_in("service").post("/meetings", data={"client": "FW1017", "day": "2026-12-30", "text": self.text} | more).text
            self.assertIn(say("meeting_incomplete"), page)
        self.assertEqual(self.sign_in("payments").get("/meetings/new").status_code, 404)
        self.assertEqual(len(self.parts.database.rows("contacts")), before)

    def test_the_ai_is_never_asked_whether_it_was_a_meeting(self):
        """Its instructions stay as they were tested."""
        self.assertNotIn("Meeting", self.parts.notes.choices["how"])
        self.assertIn("Meeting", self.parts.database.fields.parts["contacts"].fields["how"].choices)

    def test_the_link_gives_no_other_tool_the_new_field(self):
        """A tool gets only the fields that connections.json names, so nothing new reaches it by itself."""
        for tool, lists in self.parts.link.allowed.items():
            self.assertNotIn("Looked after by", [name for names in lists.values() for name in names], tool)

    # PAG-07

    def news(self, browser, address="/"):
        found = re.search(r'href="/news"[^>]*>News(?:<span class="count">(\d+))?', browser.get(address).text)
        return int(found[1] or 0)

    def test_news_counts_a_new_task_until_it_was_opened(self):
        leader, browser = self.sign_in("teamleader"), self.sign_in("service")
        leader.post("/tasks", data={"client": "FW1017", "what": "Ring him today", "due": "5 January 2027"})
        self.assertEqual(self.news(browser), 0)  # still the leader's own
        number = self.parts.database.rows("tasks")[-1]["task_id"]
        leader.post(f"/tasks/{number}", data={"do": "give", "owner": FARAH})
        self.assertEqual((self.news(browser), self.news(browser, "/clients")), (1, 1))
        self.assertIn("Ring him today", browser.get("/news").text)
        self.assertEqual((self.news(browser), self.news(leader)), (0, 0))
        self.assertIn("Ring him today", browser.get("/news").text)
        leader.post(f"/tasks/{number}", data={"do": "give", "owner": ELLIS})
        self.assertNotIn("Ring him today", browser.get("/news").text)
        self.assertEqual(self.sign_in("payments").get("/news").status_code, 404)

    # PAG-08

    def test_the_reports_are_for_the_team_leader_and_count_right(self):
        page = self.open("teamleader", "/reports")
        self.assertRegex(page, r"Colin Strathdee</a>: 3<")
        self.assertRegex(page, r"Harriet Colwell</a>: 1<")
        contacts = self.parts.database.rows("contacts")
        for reason in {row["reason"] for row in contacts}:
            count = sum(row["reason"] == reason and row["date"] >= "2026-01-01" for row in contacts)
            self.assertRegex(page, rf'<th scope="row">{re.escape(reason)}</th><td><svg[^\n]*</svg> {count}</td>')
        self.assertEqual(sum(int(one) for one in re.findall(r"</svg> (\d+)</td>", page.partition("Contacts by month")[2])), sum(row["date"] >= "2026-01-01" for row in contacts))
        payments = page.partition("Payments not finished")[2].partition("</section>")[0]
        self.assertIn("On hold. Reason not shown.", payments)
        self.assertNotIn("On hold. Reason not shown. ", payments)
        for who in ("service", "newbusiness", "payments", "mlro", "headcompliance", "admin", "dpo"):
            self.assertEqual(self.sign_in(who).get("/reports").status_code, 404, who)


if __name__ == "__main__":
    unittest.main()
