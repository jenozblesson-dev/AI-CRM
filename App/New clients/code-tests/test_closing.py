"""An application without a reply closes by itself, and can come back."""
from datetime import date
from unittest import mock

from helpers import unittest
from test_messages import Messages

from app import checking, gate


class Closing(Messages):
    def days(self, first, last):
        for number in range(date(2027, *first).toordinal(), date(2027, *last).toordinal() + 1):
            day = date.fromordinal(number)
            self.on(day.day, day.month)

    def application(self, number="AP-0001"):
        return next(row for row in self.rows("applications") if row["application_id"] == number)

    def state(self, number="AP-0001"):
        row = self.application(number)
        return row["stage"], row["closed_on"], row["closed_because"], self.parts.crm.client(row["client_id"])["client"]["status"]

    def writes(self, client_id, day, words="I am sorry for the wait", **more):
        """The client sends an email, and the CRM files it."""
        number = len(self.parts.crm.client(client_id).get("contacts", ()))
        self.parts.crm.add_contact(client_id, dict(contact_id=f"C{number + 100}", client_id=client_id, date=day, how="Email", direction="From client", what_was_said=words, reason="New client", **more))


OPEN, CLOSED = ("Waiting for the client", None, None, "Not open yet"), ("Closed", "2027-02-03", "No reply", "Application closed")


class WithoutAReply(Closing):
    def test_rowan_ackerley_never_replies(self):
        """MSG-05 and G3"""
        self.days((1, 4), (2, 2))
        self.assertEqual(self.state(), OPEN)
        self.days((2, 3), (2, 12))
        self.assertEqual(self.state(), CLOSED)
        self.assertEqual(self.sent(), [("M1", "2027-01-04"), ("M3", "2027-01-11"), ("M4", "2027-01-18"), ("M5", "2027-02-03")])
        self.assertIn("so we closed your application for the Investment Account of Rowan Ackerley on 3 February 2027", self.words().replace("ISA", "Investment Account").replace("Pension", "Investment Account"))
        self.assertIn("within 12 months", self.words())
        self.assertEqual([row["what_was_done"] for row in self.rows("ai_saves")][-2:], ["Sent M5: We closed your application", "Closed the application: No reply"])

    def test_an_agreed_pause_or_a_complaint_keeps_it_open(self):
        """The second client of G18, MSG-15 and G47. When the pause ends, all days start again."""
        for change in {"support_notes": [{"support": "No letters until 1 March 2027, agreed with the client"}]}, {"open_complaint": "Yes"}:
            with self.subTest(change):
                self.setUp()
                self.days((1, 4), (1, 20))
                self.parts.crm.change("FW1016", **change)
                self.days((1, 21), (2, 10))
                self.assertEqual((self.state(), len(self.sent()), [kind for kind, _ in self.waiting("AP-0001")]), (OPEN, 3, ["M2"]))
                self.parts.crm.change("FW1016", support_notes=[], open_complaint="No")
                self.days((2, 11), (3, 13))
                self.assertEqual((self.state()[0], self.sent()[3:]), ("Closed", [("M2", "2027-02-11"), ("M3", "2027-02-18"), ("M4", "2027-02-25"), ("M5", "2027-03-13")]))

    def test_an_email_from_the_client_keeps_it_open(self):
        self.days((1, 4), (1, 18))
        self.writes("FW1016", "2027-01-18")
        self.days((1, 19), (2, 10))
        self.assertEqual((self.state(), self.sent()[3]), (OPEN, ("M2", "2027-02-03")))

    def test_an_email_from_before_the_last_request_does_not_count(self):
        self.writes("FW1016", "2027-01-04")
        self.days((1, 4), (2, 3))
        self.assertEqual(self.state(), CLOSED)

    def test_two_values_for_the_days(self):
        """G42: each application follows the value of the day of its last request."""
        self.add_value("close_after", "2027-02-01", 20)
        self.days((1, 4), (1, 31))
        self.day = date(2027, 2, 1)
        self.take(11)
        self.days((2, 1), (2, 20))
        self.assertEqual((self.state(), self.state("AP-0002")[0]), (CLOSED, "Waiting for the client"))
        self.assertIn("We close your application on 21 February 2027", self.words("AP-0002"))
        self.on(21, 2)
        self.assertEqual(self.state("AP-0002")[:2], ("Closed", "2027-02-21"))

    def test_reminders_that_could_not_go_out_in_time_start_a_new_request(self):
        self.on(4)
        self.parts.crm.change("FW1016", open_complaint="Yes")
        self.days((1, 5), (2, 10))
        self.assertEqual(self.sent(), [("M1", "2027-01-04")])
        self.parts.crm.change("FW1016", open_complaint="No")
        self.days((2, 11), (3, 13))
        self.assertEqual(self.sent()[1:], [("M2", "2027-02-11"), ("M3", "2027-02-18"), ("M4", "2027-02-25"), ("M5", "2027-03-13")])


class OriginalPapers(Closing):
    """MSG-16 and G48"""

    def task(self, *by_post):
        """Ravi Kesteven sent these papers, and never replied. Gives the task of New Business."""
        self.setUp()
        self.take(11)
        for place, value in enumerate(by_post, 1):
            self.change_paper(11, place, original_by_post=value)
        self.days((1, 4), (2, 3))
        self.assertEqual(self.state("AP-0002")[0], "Closed")
        return [(row["finding_kind"], row["what"]) for row in checking.open_ones(self.parts) if row["application_id"] == "AP-0002"]

    def test_one_task_with_two_lists(self):
        self.assertEqual(self.task("No", "No", "No"), [])
        self.assertEqual(self.task("No", "Yes", "Not recorded"), [("Original papers", "Send back: Driving licence of Ravi Kesteven. Check if we hold an original: Proof of address of Ravi Kesteven.")])
        self.assertEqual(self.task("No", "No", None), [("Original papers", "Check if we hold an original: Proof of address of Ravi Kesteven.")])
        address = f"/please-check/{checking.open_ones(self.parts)[0]['finding_id']}"
        browser = self.sign_in("newbusiness")
        self.assertIn("This is done", browser.get(address).text)
        browser.post(address, data={"choice": "done"})
        self.on(4, 2)
        self.assertEqual((checking.open_ones(self.parts), self.state("AP-0002")[0], self.rows("suggestions")), ([], "Closed", []))


class ByAPerson(Closing):
    def test_with_the_switch_off_it_waits_for_a_click(self):
        """The part of G37 about closing"""
        self.days((1, 4), (2, 2))
        with mock.patch.object(gate, "may_work_alone", return_value=False):
            self.on(3, 2)
            self.assertEqual((self.state(), [kind for kind, _ in self.waiting("AP-0001")]), (OPEN, ["M5"]))
            number, browser = self.rows("messages")[-1]["message_id"], self.sign_in("newbusiness")
            self.assertIn("Send this message and close the application", browser.get(f"/messages/{number}").text)
            browser.post(f"/messages/{number}", data={"send": "yes"})
        self.assertEqual(self.state(), CLOSED)

    def test_a_person_does_not_close_it(self):
        self.days((1, 4), (2, 2))
        with mock.patch.object(gate, "may_work_alone", return_value=False):
            self.on(3, 2)
            number, browser = self.rows("messages")[-1]["message_id"], self.sign_in("newbusiness")
            browser.get(f"/messages/{number}")
            browser.post(f"/messages/{number}", data={"send": "no"})
        self.days((2, 4), (2, 6))
        self.assertEqual((self.state(), self.waiting("AP-0001"), len(self.sent())), (OPEN, [], 3))

    def test_a_reply_in_the_same_minute_wins(self):
        self.days((1, 4), (2, 2))
        with mock.patch.object(gate, "may_work_alone", return_value=False):
            self.on(3, 2)
            number, browser = self.rows("messages")[-1]["message_id"], self.sign_in("newbusiness")
            browser.get(f"/messages/{number}")
            self.writes("FW1016", "2027-02-03")
            browser.post(f"/messages/{number}", data={"send": "yes"})
        self.assertEqual(self.state(), OPEN)


class ComingBack(Closing):
    def setUp(self):
        super().setUp()
        self.days((1, 4), (2, 3))

    def test_the_head_of_new_business_opens_it_again(self):
        """OPN-08"""
        self.on(1, 3)
        self.assertEqual(checking.open_ones(self.parts), [])
        self.writes("FW1016", "2027-03-02")
        self.on(2, 3)
        [finding] = checking.open_ones(self.parts)
        self.assertEqual((finding["finding_kind"], finding["what"]), ("Reply after closing", "The client wrote on 2 March 2027. We closed the application on 3 February 2027, because of: No reply."))
        address = f"/please-check/{finding['finding_id']}"
        adviser, head = self.sign_in("newbusiness"), self.sign_in("headnewbusiness")
        self.assertIn("Only the Head of New Business can open it again.", adviser.get(address).text)
        self.assertNotIn("<button name=\"choice\"", adviser.get(address).text)
        adviser.post(address, data={"choice": "again"})
        self.assertEqual(self.state(), CLOSED)
        page = head.get(address).text
        for words in "I am sorry for the wait", "Open it again, the AI was wrong", "Open it again, another reason", "What kind of mistake":
            self.assertIn(words, page)
        self.assertIn("Please choose the kind of mistake", head.post(address, data={"choice": "wrong"}).text)  # AUT-09
        self.assertEqual(self.state(), CLOSED)
        head.post(address, data={"choice": "again"})
        [line] = [row for row in self.rows("ai_saves") if row["what_was_done"].startswith("Closed the application")]
        [undo] = self.rows("undos")
        self.assertEqual((line["undone"], undo["line_number"], undo["why"], undo["undo_mistake"]), ("Yes", line["line_number"], "Another reason", None))
        self.on(2, 3)
        self.assertEqual(self.state(), OPEN)
        self.assertEqual(self.sent()[-1], ("M2", "2027-03-02"))
        self.assertEqual(self.words().count("\n- "), 5)
        self.assertEqual({row["asked_on"] for row in self.rows("needed_papers")}, {"2027-03-02"})

    def test_it_can_stay_closed_and_is_not_asked_twice(self):
        self.writes("FW1016", "2027-02-04", "Thank you")
        self.on(4, 2)
        address = f"/please-check/{checking.open_ones(self.parts)[0]['finding_id']}"
        head = self.sign_in("headnewbusiness")
        head.get(address)
        head.post(address, data={"choice": "stay"})
        self.days((2, 5), (2, 6))
        self.assertEqual((self.state(), checking.open_ones(self.parts)), (CLOSED, []))

    def test_after_the_months_it_does_not_come_back(self):
        self.writes("FW1016", "2028-02-04")
        self.day = date(2028, 2, 3)
        self.assertEqual(self.after_the_round(), 1)
        self.setUp()
        self.writes("FW1016", "2028-02-04")
        self.day = date(2028, 2, 4)
        self.assertEqual(self.after_the_round(), 0)

    def after_the_round(self):
        from app import steps
        steps.run_once(self.parts)
        return len(checking.open_ones(self.parts))

    def test_a_stop_while_closing_leaves_one_message(self):
        """Closed by the tool in one go: all or nothing."""
        self.setUp_open()
        real = self.parts.crm.set_status

        def stop(*given):
            real(*given)
            raise KeyboardInterrupt

        with mock.patch.object(self.parts.crm, "set_status", side_effect=stop), self.assertRaises(KeyboardInterrupt):
            self.on(3, 2)
        self.assertEqual((self.application()["stage"], len(self.sent())), ("Waiting for the client", 3))
        self.on(3, 2)
        self.assertEqual((self.state(), len(self.sent())), (CLOSED, 4))
        self.assertEqual(sum(one["reason"] == "Message from us" for one in self.parts.crm.client("FW1016")["contacts"]), 4)

    def setUp_open(self):
        Messages.setUp(self)
        self.days((1, 4), (2, 2))


if __name__ == "__main__":
    unittest.main()
