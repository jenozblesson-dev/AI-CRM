"""RUN-15: the list of bank holidays ends. The team leader hears of it in time, and no date is guessed after its end."""
import re
import sys
import unittest
from datetime import date
from html import unescape
from unittest import mock

from test_attention import AttentionTest as _Attention

from app import access, computed, days, rules, saving, search

HOLIDAYS = "bank_holidays_england"
UNKNOWN = "Rules need checking. Bank holidays in England and Wales. They are no working days: there is no value yet for 1 January 2028."
WARNING = "The list of bank holidays ends on 31 December 2027. Please ask the Payments Manager for the next year. It must be added here too."


class HolidaysTest(_Attention):
    def setUp(self):
        super().setUp()
        self.ends(2027)

    def ends(self, year):
        self.entries(*[one for one in rules.RULES[HOLIDAYS]["values"] if (one["from"] or "") <= f"{year}-01-01"], {"from": f"{year + 1}-01-01", "value": None})

    def entries(self, *values):
        self.patch(mock.patch.dict(rules.RULES, {HOLIDAYS: rules.RULES[HOLIDAYS] | {"values": list(values)}}))

    def patch(self, one):
        one.start()
        self.addCleanup(one.stop)

    def on(self, *day):
        """The whole app has another today."""
        for name, module in list(sys.modules.items()):
            if name.startswith("app.") and hasattr(module, "TODAY") and isinstance(module.TODAY, date):
                self.patch(mock.patch.object(module, "TODAY", date(*day)))

    def ask_for_a_new_address(self, day, number="A901", done=None):
        self.parts.database.add("address_changes", **{next(iter(self.parts.records.fields.parts["address_changes"].fields)): number}, client_id="FW1010", date_asked=day, new_address="1 Beacon Hill, Fernbridge, FB3 2QA", date_changed=done)

    def lines(self, who="teamleader"):
        """The most urgent client stands in the green panel, the others in the list below it."""
        return re.findall(r'<section class="green">.*?</section>|<li><div><strong>.*?</li>', self.today(who), re.S)

    def test_the_team_leader_is_told_in_time(self):
        self.on(2027, 6, 29)
        self.assertNotIn("list of bank holidays", self.today("teamleader"))
        self.on(2027, 7, 1)
        self.assertIn(WARNING, self.today("teamleader"))
        self.assertNotIn("list of bank holidays", self.today("service"))
        self.on(2028, 2, 1)
        self.assertIn(WARNING, self.today("teamleader"))
        self.entries(*rules.RULES[HOLIDAYS]["values"], {"from": "2028-01-01", "value": ["2028-01-03"]})  # the next year stands behind the empty entry
        self.assertNotIn("list of bank holidays", self.today("teamleader"))

    def test_the_end_comes_from_all_entries(self):
        listed = rules.RULES[HOLIDAYS]["values"]
        self.assertEqual(rules.holidays_end(), date(2027, 12, 31))
        self.entries(*listed, {"from": "2029-01-01", "value": ["2029-01-01"]})  # 2028 is still missing
        self.assertEqual(rules.holidays_end(), date(2027, 12, 31))
        self.assertRaises(rules.NoHolidays, rules.is_working_day, date(2028, 5, 2))
        for values in ([*listed, {"from": "2028-01-01", "value": ["2028-01-03"]}], [*listed[:-1], {"from": "2028-01-01", "value": ["2028-01-03"]}, {"from": "2029-01-01", "value": None}]):
            self.entries(*values)
            self.assertEqual(rules.holidays_end(), date(2028, 12, 31))
            self.assertEqual([rules.is_working_day(date(2028, 1, day)) for day in (3, 4)], [False, True])
            self.assertRaises(rules.NoHolidays, rules.is_working_day, date(2029, 1, 2))

    def test_only_the_date_that_needs_the_list_is_empty(self):
        self.on(2027, 12, 30)
        before = self.lines()
        self.ask_for_a_new_address("2027-12-30")
        after = self.lines()
        new, = [one for one in after if one not in before]
        self.assertEqual([one for one in after if one != new], before)
        for words in ("FW1010", "30 December 2027", "is empty", UNKNOWN, "A901"):
            self.assertIn(words, new)

    def test_past_the_end_what_is_surely_late_stays_late(self):
        self.ask_for_a_new_address("2027-12-01", "A901")
        self.ask_for_a_new_address("2027-12-30", "A902")
        self.ask_for_a_new_address("2027-12-01", "A903", "2027-12-02")
        self.on(2028, 1, 10)
        self.assertEqual([computed.add("address_changes", {"date_asked": asked, "date_changed": None})["late"] for asked in ("2026-12-01", "2028-01-05", "2025-12-30")], ["Yes", None, None])
        rows = {row["client_id"] + row["date_asked"] + (row["date_changed"] or ""): computed.add("address_changes", row) for row in self.parts.database.rows("address_changes") if row["client_id"] == "FW1010"}
        self.assertEqual([(row["working_days"], row["late"]) for row in rows.values()], [(None, "Yes"), (None, None), (1, "No")])
        page = "".join(self.lines())
        self.assertIn("asked for on 1 December 2027, is not finished. It was due on", page)
        self.assertIn(UNKNOWN, page)
        browser = self.sign_in("service")
        for address in ("/clients/FW1010", "/clients", "/tasks", "/records/address_changes/A902"):
            self.assertEqual(browser.get(address).status_code, 200, address)
        self.assertIn(UNKNOWN, unescape(browser.get("/records/address_changes/A902").text))
        self.assertNotIn(UNKNOWN, unescape(browser.get("/records/address_changes/A903").text))

    def test_a_new_client_is_saved_and_its_tasks_wait_for_a_date(self):
        self.on(2027, 12, 31)
        self.arrive("P10")
        tasks = [row for row in self.parts.database.rows("tasks") if row["client_id"] == "FW3001"]
        self.assertTrue(tasks)
        self.assertEqual({row["due"] for row in tasks}, {None})
        page = unescape(self.sign_in("newbusiness").get("/tasks").text)
        self.assertIn(UNKNOWN, page)
        self.assertNotIn("Late:", page)
        self.assertIn(UNKNOWN, unescape(self.sign_in("newbusiness").get("/clients/FW3001").text))
        self.assertNotIn("FW3001", "".join(self.lines("newbusiness")))
        self.assertIn(f"{saving.CHECK_NEEDED}. {UNKNOWN}", self.parts.database.rows("ai_saves")[0]["second_check"])

    def test_an_answer_says_that_a_day_is_not_known(self):
        self.ask_for_a_new_address("2027-12-30")
        self.on(2028, 1, 10)
        raw = {"filters": [{"field": "Later than allowed?", "test": "is", "value": "Yes"}], "show": [], "do": "List", "of": ""}
        found = search.run(search.read("Address change", raw, self.parts.records.fields), self.parts.records, access.of({"job": "Customer Services team leader"}))
        self.assertIn(UNKNOWN, found.notes)

    def test_a_reply_without_a_date_waits_and_says_why(self):
        self.on(2027, 12, 31)
        self.assertIsNone(days.due(1))
        note = {"problem": False, "tasks": [{"what": "Reply", "due": None, "from": "", "no_date": UNKNOWN}], "only_tasks": True}
        failed = self.parts.saving._check_note({"note": note})
        self.assertEqual([one.words for one in failed], [UNKNOWN])


for _name in [name for name in dir(_Attention) if name.startswith("test_")]:
    setattr(HolidaysTest, _name, None)
del _Attention


if __name__ == "__main__":
    unittest.main()
