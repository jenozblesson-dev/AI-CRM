"""The record of each step, message, view and choice."""
import sqlite3
from datetime import date
from unittest import mock

from helpers import unittest
from test_opening import APPROVED, CALL, CHECKING, MORE, WithTheAmlTeam

from app import checking, closing, log, main, reserve, rules, steps, unusual


class Recorded(WithTheAmlTeam):
    def entries(self, number="AP-0002"):
        return [one for one in log.entries(self.parts.database) if number is None or one["application"] == number]

    def steps_of(self, number="AP-0002"):
        return [one["step"] for one in self.entries(number)]

    def record_page(self, address="/record"):
        return self.sign_in("headcompliance").get(address).text


class EveryStep(Recorded):
    def test_from_the_form_to_the_open_account(self):
        """REC-01"""
        self.case(1, APPROVED)
        self.assertEqual(self.steps_of(), ["Took over the client", "Read the application form", "Worked out what we need", "Sent M1: We have your application", "The checks started",
                                           "The checks are done", "Opened the account", "Sent M6: Welcome"])
        page = self.record_page("/record?application=AP-0002")
        for step in self.steps_of():
            self.assertIn(step, page)
        self.assertNotIn("AP-0001", page)
        read = next(one for one in self.entries() if one["step"].startswith("Read"))
        self.assertEqual((read["client"], read["at"][:10], "AI model" in read["who"]), ("FW3001", "2027-01-04", True))
        self.assertEqual(next(one["who"] for one in self.entries() if one["step"].startswith("Opened")), "Onboarding tool")

    def test_each_rule_names_its_document_with_the_version(self):
        self.case(1, APPROVED)
        versions = rules.load()["documents"]
        listed = next(one["documents"] for one in self.entries() if one["step"] == "Worked out what we need")
        self.assertEqual(listed["10"], versions["10"])
        self.assertIn(f"10, version {versions['10']}", self.record_page())
        for one in self.entries():
            self.assertLessEqual(one["documents"].items(), versions.items())

    def test_what_a_person_decides_and_sends(self):
        self.take(1, first_amount=6000)
        [finding] = checking.open_ones(self.parts)
        browser = self.sign_in("newbusiness")
        browser.get(f"/please-check/{finding['finding_id']}")
        browser.post(f"/please-check/{finding['finding_id']}", data={"answer": "5,000"})
        entry = next(one for one in self.entries() if one["step"] == "Answered a question")
        self.assertEqual((entry["who"], entry["details"]), ("Gethin Rowe", "Question 1 of this application"))
        self.assertNotIn("5,000", self.record_page())

    def test_nothing_is_recorded_when_nothing_happens(self):
        self.case(1, CHECKING)
        before = len(self.entries(None))
        for _ in range(3):
            steps.run_once(self.parts)
        self.assertEqual(len(self.entries(None)), before)

    def test_closing_and_opening_again(self):
        self.days((1, 4), (2, 3))
        self.assertIn("Closed the application: No reply", self.steps_of("AP-0001"))

    def test_switches_and_second_checks(self):
        self.case(1, APPROVED)
        browser = self.sign_in("headnewbusiness")
        browser.post("/done-by-the-ai/switch", data={"job": "ONB-2", "put": "Off"})
        line = next(row["line_number"] for row in self.rows("ai_saves") if row["what_was_done"].startswith("Opened"))
        browser.post(f"/done-by-the-ai/{line}", data={"result": "Right"})
        found = {one["step"]: one for one in self.entries(None)}
        self.assertEqual(found["Switched off: Automatic opening"]["who"], self.parts.staff.get("headnewbusiness")["person"])
        self.assertIn(f"Second check of line {line}: Right", found)


class EveryView(Recorded):
    def test_who_looked_at_an_application(self):
        self.case(1, CHECKING)
        self.sign_in("service").get("/applications/AP-0002")
        self.assertEqual([(one["step"], one["who"]) for one in self.entries()][-1], ("Looked at the application", self.parts.staff.get("service")["person"]))

    def test_every_page_is_in_the_list_of_views(self):
        """A new page cannot be forgotten."""
        from app import views
        pages = {route.path for route in main.create_app(self.parts).routes if "GET" in getattr(route, "methods", ())}
        self.assertEqual(pages - set(views.LOOKED) - views.NOT_A_VIEW, set())

    def test_a_question_looks_like_the_application(self):
        """Nobody can read from the record that a question is open while the AML team has the case."""
        self.take(1, first_amount=6000)
        [finding] = checking.open_ones(self.parts)
        self.sign_in("newbusiness").get(f"/please-check/{finding['finding_id']}")
        self.assertEqual(self.steps_of()[-1], "Looked at the application")

    def test_a_try_without_access(self):
        """G33"""
        self.take(1)
        for name in ("payments", "headfinance"):
            browser = self.sign_in(name)
            for address in ("/applications", "/applications/AP-0002"):
                self.assertNotIn("FW3001", browser.get(address).text)
                last = self.entries(None)[-1]
                self.assertEqual((last["step"], last["who"], last["details"]), ("Was refused", self.parts.staff.get(name)["person"], f"GET {address}"))

    def test_a_direct_request_to_open_the_account(self):
        """G6"""
        self.case(1, CHECKING)
        browser = self.sign_in("newbusiness")
        self.assertIn(browser.post("/applications/AP-0002/open").status_code, (404, 405))
        self.assertEqual((self.account()[0], self.entries()[-1]["step"], self.entries()[-1]["details"]), ("Being checked", "Was refused", "POST /applications/AP-0002/open"))
        self.browser().post("/applications/AP-0002/open")
        self.assertEqual(self.entries()[-1]["who"], "Nobody was signed in")

    def test_only_compliance_reads_it(self):
        self.case(1, APPROVED)
        for name in ("newbusiness", "headnewbusiness", "service", "analyst", "dpo", "mlro", "admin"):
            self.assertEqual(self.sign_in(name).get("/record").status_code, 404, name)
        self.assertIn("Looked at the record", self.record_page() + self.record_page())

    def test_names_and_typed_words_are_not_copied_into_it(self):
        self.sign_in("newbusiness").get("/applications", params={"find": "Rowan"})
        self.assertNotIn("Rowan", str(self.entries(None)))


class NothingThatGivesTheAmlTeamAway(Recorded):
    def test_passing_a_paper_on_looks_like_a_question_that_closed(self):
        """PAP-08. That M1 did not go out in the first case is seen beside its messages anyway."""
        passed, fine = self.two_unusual_papers()
        self.assertEqual(self.stage(passed), "Being checked")
        words = lambda number: [(one["step"], one["who"], len(one["at"])) for one in self.entries(number) if not one["step"].startswith("Sent M1")]  # noqa: E731
        self.assertEqual(words(passed), words(fine))
        self.assertNotIn("question", str(words(passed)))
        everything = str(self.entries(None))
        for hint in ("suspic", "Looks fine", "extension", "Phone", "no longer so"):
            self.assertNotIn(hint, everything)

    def two_unusual_papers(self):
        found, changed = [], [("changed", "This PDF was changed after it was made.")]
        signs = mock.patch.object(unusual, "signs", side_effect=lambda paper, *_: changed if paper["type"] == "Proof of address" and paper["paper_id"].startswith(("FW3003", "FW3001")) else [])
        signs.start()
        self.addCleanup(signs.stop)
        for number, choice in ((3, "aml"), (1, "fine")):
            application = self.take(number)
            browser, finding = self.sign_in("newbusiness"), next(row for row in checking.open_ones(self.parts) if row["application_id"] == application)
            browser.get(f"/please-check/{finding['finding_id']}")
            browser.post(f"/please-check/{finding['finding_id']}", data={"choice": choice, "reason": "The client joined two pages"})
            steps.run_once(self.parts)
            found.append(application)
        return found

    def test_a_question_in_the_time_of_the_aml_team_is_not_named(self):
        """Only New Business sees that a question is open."""
        self.case(1, CHECKING)
        before = self.steps_of()
        with self.parts.database.change() as db:
            checking.add(self.parts, db, "AP-0002", checking.WILL_NOT_SAY, "x")
        self.assertEqual(self.steps_of(), before)

    def test_the_call_is_not_in_it(self):
        self.case(1, CHECKING)
        self.case(26, CALL)
        self.assertEqual(self.steps_of("AP-0002"), self.steps_of("AP-0003"))

    def test_more_papers_is_in_it(self):
        self.case(25, MORE)
        self.assertIn("More papers are needed", self.steps_of())


class NobodyCanChangeIt(Recorded):
    def test_not_in_the_tool(self):
        """REC-02"""
        self.case(1, CHECKING)
        for order in ("UPDATE record SET who = 'x'", "DELETE FROM record"):
            with self.assertRaises(sqlite3.DatabaseError), self.parts.database.change() as db:
                db.execute(order)
        self.assertNotIn("changed outside", self.record_page())

    def outside(self, order, table="record"):
        """Somebody opens the file with another program. That can also take away what stops a change."""
        with self.parts.database.change() as db:
            for name in "no_change", "no_delete":
                db.execute(f"DROP TRIGGER IF EXISTS {table}_{name}")
            db.execute(order)

    def test_a_change_outside_the_tool_is_shown(self):
        """G29"""
        self.case(1, CHECKING)
        self.outside("UPDATE record SET who = 'Somebody else' WHERE id = 3")
        self.assertIn("The record was changed outside this tool. The first entry affected is number 3.", self.record_page())

    def test_a_deleted_entry_is_shown(self):
        self.case(1, CHECKING)
        last = self.entries(None)[-1]["id"]
        self.outside(f"DELETE FROM record WHERE id = {last}")
        self.assertEqual(log.first_changed(self.parts.database), last)

    def test_entries_that_were_deleted_at_the_end_stay_missing(self):
        """The next entry must not hide the gap. Both parts of the record are made in the same way."""
        for chain in log.RECORD, reserve.RESERVED:
            for deleted in 1, 3:
                for forgets in False, True:  # whether the number of the last entry, which SQLite keeps beside the list, was deleted too
                    for restarts in False, True:
                        with self.subTest(chain.table, deleted=deleted, forgets=forgets, restarts=restarts):
                            self.setUp()
                            chain.make(self.parts.database)
                            for number in range(5):
                                self.enter(chain, number)
                            last = chain.entries(self.parts.database)[-1]["id"]
                            self.assertIsNone(chain.first_changed(self.parts.database))
                            self.outside(f"DELETE FROM {chain.table} WHERE id > {last - deleted}", chain.table)
                            if forgets:
                                self.outside(f"DELETE FROM sqlite_sequence WHERE name = '{chain.table}'", chain.table)
                            if restarts:
                                chain.make(self.parts.database)
                            self.assertEqual(chain.first_changed(self.parts.database), last - deleted + 1)
                            self.enter(chain, 6)
                            self.enter(chain, 7)
                            self.assertEqual(chain.first_changed(self.parts.database), last - deleted + 1)

    def test_a_limit_when_somebody_also_writes_another_last_number(self):
        """Who can write into the file outside the tool can also put this number right. Nothing on the same laptop can show that."""
        self.case(1, CHECKING)
        last = self.entries(None)[-1]["id"]
        self.outside(f"DELETE FROM record WHERE id = {last}")
        self.outside(f"UPDATE sqlite_sequence SET seq = {last - 1} WHERE name = 'record'")
        self.assertIsNone(log.first_changed(self.parts.database))

    def enter(self, chain, number):
        with self.parts.database.change() as db:
            chain.add(db, **dict.fromkeys(chain.fields, "") | {"who": str(number)})

    def test_a_step_that_is_not_saved_is_not_recorded(self):
        before = len(self.entries(None))
        with self.assertRaises(ValueError), self.parts.database.change() as db:
            log.add(self.parts, db, "Something", "Somebody")
            raise ValueError
        self.assertEqual(len(self.entries(None)), before)


class OldApplications(Recorded):
    def test_closed_for_more_than_12_months(self):
        """REC-03"""
        self.days((1, 4), (2, 3))
        for day, listed in ((date(2028, 2, 3), False), (date(2028, 2, 4), True)):
            self.day = day
            with self.subTest(day):
                page = self.record_page("/record/due-for-deletion")
                self.assertEqual("AP-0001" in page, listed)
                self.assertIn("This tool deletes nothing", page)
        self.assertEqual(self.application("AP-0001")["stage"], closing.CLOSED)
        self.assertEqual(self.sign_in("service").get("/record/due-for-deletion").status_code, 404)


class TwoPeople(Recorded):
    """RUN-02 and G25: only the first one counts."""
    DONE = "This was already done."

    def both(self, name, look, address, data):
        first, second = self.sign_in(name), self.sign_in(name)
        for browser in (first, second):
            browser.get(look)
        answers = [browser.post(address, data=data).text for browser in (first, second)]
        self.assertNotIn(self.DONE, answers[0])
        self.assertIn(self.DONE, answers[1])

    def test_a_question(self):
        self.take(1, first_amount=6000)
        address = f"/please-check/{checking.open_ones(self.parts)[0]['finding_id']}"
        self.both("newbusiness", address, address, {"answer": "5,000"})
        self.assertEqual(len(self.rows("suggestions")), 1)

    def test_setting_an_account_back(self):
        self.case(1, APPROVED)
        self.both("headnewbusiness", "/applications/AP-0002", "/applications/AP-0002/set-back", {"reason": "Other", "why": "Another reason"})
        self.assertEqual(len(self.rows("set_backs")), 1)

    def test_ending_an_application(self):
        self.case(26, CALL)
        self.both("headnewbusiness", "/applications/AP-0002", "/applications/AP-0002/did-not-go-ahead", {})

    def test_looking_again(self):
        self.take(16)
        self.days((1, 4), (2, 3))
        self.both("newbusiness", "/look-again/AP-0002", "/look-again/AP-0002", {"send": "no"})
        self.assertEqual(len(self.rows("looks_again")), 1)

    def test_a_mark_for_the_portal(self):
        self.take(12)
        row = next(row for row in self.rows("needed_papers") if row["ask_on_portal"] == "Yes" and row["application_id"] == "AP-0002")
        self.both("newbusiness", "/applications/AP-0002", "/applications/AP-0002/not-on-the-portal", {"type": row["type"], "person_id": row["person_id"] or ""})


if __name__ == "__main__":
    unittest.main()
