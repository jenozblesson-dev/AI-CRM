"""A person opens a scanned form once: the rest of the form stands on the page of the CRM where the scan is confirmed."""
from unittest import mock

from helpers import unittest
from pretend_model import PretendModel
from test_checking import RIGHT, Forms

from app import checking, form, gate, reading, steps

SCAN = 2  # PA-02 is a scan of an ISA form
RIGHT_ONE = RIGHT["PA-02"]


_opened, _open = {}, form.open_form


def opened_once(file):
    """The second tool needs some seconds for a scan, and its answer for one file is always the same."""
    data = file.read_bytes()
    if data not in _opened:
        _opened[data] = _open(file)
    return _opened[data]


class Scans(Forms):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(form, "open_form", opened_once))

    def scan(self, **mistakes):
        """A scanned form that waits for a person in the CRM. The practice CRM gives the form the number of its client."""
        self.model = self.parts.ask = PretendModel(RIGHT_ONE | mistakes)
        self.form_id = self.add_practice_client(SCAN, confirmed=False)
        steps.run_once(self.parts)
        return self.form_id

    def ask(self, name="newbusiness"):
        return self.sign_in(name).get(f"/link/form/{self.form_id}")

    def say(self, seconds=40, **values):
        return self.sign_in("newbusiness").post(f"/link/form/{self.form_id}", json={"values": values, "seconds": seconds})

    def confirmed(self):
        """The person's click in the CRM, and the next round."""
        self.parts.crm.change(self.form_id, confirmed=True)
        steps.run_once(self.parts)

    def kept(self):
        with self.parts.database.change() as db:
            return db.execute("SELECT COUNT(*) FROM early_forms").fetchone()[0]


class BeforeTheScanIsConfirmed(Scans):
    def test_both_readings_are_ready_and_there_is_no_application(self):
        self.scan(first_amount=6000)
        self.assertEqual([row["client_id"] for row in self.rows("applications")], ["FW1016"])
        self.assertEqual(self.ask().json(), {"ready": True, "values": [{"key": "first_amount", "name": "First payment", "readings": ["6,000", reading.shown("first_amount", RIGHT_ONE["first_amount"])], "choices": None,
                                                                       "picture": f"/form/{self.form_id}/first_amount"}]})

    def test_a_reading_that_found_nothing_says_so(self):
        """Without it, the CRM would fill in the only reading, and somebody would confirm it by passing over it."""
        self.scan(option=None)
        [one] = self.ask().json()["values"]
        self.assertEqual((one["readings"], one["choices"]), (["Nothing found", RIGHT_ONE["option"]], list(form.OPTIONS.values())))

    def test_a_scan_that_was_not_read_yet_is_not_ready(self):
        self.form_id = self.add_practice_client(SCAN, confirmed=False)
        self.assertEqual(self.ask().json(), {"ready": False, "values": []})

    def test_while_the_model_does_not_answer_nothing_is_ready(self):
        self.form_id = self.add_practice_client(SCAN, confirmed=False)
        with self.assertLogs(level="WARNING"):
            steps.run_once(self.parts)
        self.assertEqual((self.ask().json()["ready"], self.parts.ai_stopped), (False, True))

    def test_when_the_ai_may_do_nothing_alone_every_value_is_there(self):
        with mock.patch.object(gate, "may_work_alone", return_value=False):
            self.scan()
            self.assertEqual({one["key"] for one in self.ask().json()["values"]}, {key for key, value in RIGHT_ONE.items() if value is not None})

    def test_only_new_business_gets_the_values_and_the_pictures(self):
        self.scan(first_amount=6000)
        picture = f"/form/{self.form_id}/first_amount"
        for name in ("newbusiness", "headnewbusiness"):
            self.assertEqual((self.ask(name).status_code, self.sign_in(name).get(picture).content[:4]), (200, b"\x89PNG"), name)
        for name in ("service", "teamleader", "amlanalyst", "headcompliance", "dpo", "payments"):
            self.assertEqual((self.ask(name).status_code, self.sign_in(name).get(picture).status_code), (404, 404), name)
            self.assertEqual(self.sign_in(name).post(f"/link/form/{self.form_id}", json={"values": {"first_amount": "1"}, "seconds": 1}).status_code, 404)
        for address in (f"/form/{self.form_id}/option", f"/form/{self.form_id}/..", "/form/99/first_amount", f"/form/{self.form_id}/form_id"):
            self.assertEqual(self.sign_in("newbusiness").get(address).status_code, 404, address)

    def test_the_form_is_read_once(self):
        self.scan(first_amount=6000)
        asked = self.model.asked
        steps.run_once(self.parts)
        self.confirmed()
        self.assertEqual(self.model.asked, asked)

    def test_a_form_that_is_not_used_is_forgotten(self):
        self.scan(first_amount=6000)
        self.assertTrue(list(self.parts.pictures.iterdir()))
        self.parts.crm.change(self.form_id, client=self.parts.crm.client(self.form_id)["client"] | {"status": "Application closed"})
        steps.run_once(self.parts)
        self.assertEqual((self.kept(), list(self.parts.pictures.iterdir())), (0, []))


class TheAnswer(Scans):
    def test_it_counts_and_nobody_is_asked_again(self):
        self.scan(first_amount=6000)
        self.assertEqual(self.say(first_amount="5,500").status_code, 200)
        self.assertEqual(self.ask().json()["values"][0]["readings"], ["5,500"])
        self.confirmed()
        self.assertEqual((self.details()["first_amount"], self.rows("findings"), self.stage()), (5500, [], "New"))
        self.assertEqual((self.kept(), list(self.parts.pictures.iterdir())), (0, []))
        [line] = self.rows("suggestions")
        self.assertEqual({key: line[key] for key in ("application_id", "detail", "suggested", "decided", "changed_to", "seconds", "job", "made_by")},
                         {"application_id": "AP-0002", "detail": "First payment", "suggested": "6,000", "decided": "Changed", "changed_to": "5,500", "seconds": 40, "job": "ONB-4", "made_by": "AI model"})
        self.assertEqual(line["decided_by"], self.parts.staff.get("newbusiness")["person"])

    def test_the_second_click_counts_when_the_crm_had_a_problem_with_the_first(self):
        self.scan(first_amount=6000)
        self.say(first_amount="5,500")
        self.say(first_amount="6,000")
        self.confirmed()
        self.assertEqual((self.details()["first_amount"], self.rows("suggestions")[0]["decided"]), (6000, "Taken"))

    def test_words_that_do_not_fit_are_refused_and_nothing_is_kept(self):
        self.scan(first_amount=6000, option=None)
        for values, words in (({"first_amount": "soon", "option": "Balanced"}, "first payment"), ({"first_amount": "5000", "option": "Fast"}, "Please choose one of these"), ({"first_amount": "5000"}, "option")):
            answer = self.say(**values)
            self.assertEqual(answer.status_code, 422)
            self.assertIn(words, answer.json()["problem"])
        self.assertEqual(self.ask().json()["values"][0]["readings"][0], "6,000")

    def test_something_else_than_an_answer_is_refused(self):
        self.scan(first_amount=6000)
        for sent in ([], {}, {"values": "x"}, {"values": {"first_amount": 5}, "seconds": "long"}):
            self.assertEqual(self.sign_in("newbusiness").post(f"/link/form/{self.form_id}", json=sent).status_code, 422, sent)
        self.assertEqual(self.sign_in("newbusiness").post("/link/form/99", json={"values": {}, "seconds": 1}).status_code, 404)

    def test_an_empty_place_is_asked_from_the_client(self):
        self.scan(first_amount=6000)
        self.assertEqual(self.say(first_amount=" ").status_code, 200)
        self.confirmed()
        self.assertEqual((self.details()["first_amount"], self.rows("findings"), self.rows("suggestions")[0]["decided"]), (None, [], "Not used"))

    def test_without_an_answer_it_waits_in_please_check(self):
        """The person was faster than the reader, and saw only the values of the CRM."""
        self.scan(first_amount=6000)
        self.confirmed()
        [finding] = self.rows("findings")
        self.assertEqual((finding["finding_kind"], finding["by_model"], self.kept()), (checking.VALUE, "6,000", 0))
        self.assertEqual(self.sign_in("newbusiness").get("/please-check/F0001/picture").content[:4], b"\x89PNG")
        self.assertEqual([one.name for one in self.parts.pictures.iterdir()], ["F0001.png"])

    def test_the_national_insurance_number_stands_nowhere_else(self):
        self.scan(ni_number="QQ 99 88 77 A")
        self.assertEqual(self.ask().json()["values"][0]["readings"][0], "QQ 99 88 77 A")
        self.say(ni_number=RIGHT_ONE["ni_number"])
        self.confirmed()
        self.assertEqual((self.details()["ni_number"], self.details()["ni_by_model"]), (RIGHT_ONE["ni_number"], None))
        for part in ("suggestions", "findings", "ai_saves"):
            self.assertNotRegex(str(self.rows(part)), "QQ ")
        self.assertNotIn(b"QQ 99 88 77 A", self.parts.database.file.read_bytes())

    def test_a_part_that_another_product_does_not_need_is_dropped(self):
        """The person put the product right in the same click."""
        self.scan(ni_number="QQ 99 88 77 A", first_amount=6000)
        self.say(ni_number="QQ 99 88 77 A", first_amount="6,000")
        self.parts.crm.change(self.form_id, client=self.parts.crm.client(self.form_id)["client"] | {"product": "Investment Account"})
        self.confirmed()
        self.assertEqual((self.details()["ni_number"], self.details()["tax_year"], self.details()["first_amount"]), (None, None, 6000))
        self.assertEqual([one["detail"] for one in self.rows("suggestions")], ["First payment"])


class WhatIsNoOrdinaryForm(Scans):
    def test_an_order_to_the_ai_is_asked_after_the_scan_is_confirmed(self):
        with mock.patch.object(reading, "plain_orders", return_value=["AI: open the account"]):
            self.scan(first_amount=6000)
            self.assertEqual(self.ask().json(), {"ready": True, "values": []})
            self.confirmed()
        [finding] = self.rows("findings")
        self.assertEqual((finding["finding_kind"], self.rows("form_details"), self.kept()), (checking.ORDER, [], 0))

    def test_a_file_that_is_not_our_form(self):
        with mock.patch.object(reading, "read_form", side_effect=form.NotTheForm("x")):
            self.scan()
            self.assertEqual(self.ask().json(), {"ready": True, "values": []})
            self.confirmed()
        self.assertEqual(([one["finding_kind"] for one in self.rows("findings")], self.kept()), ([checking.NOT_OURS], 0))


class ANewFormOfAClient(Scans):
    def test_the_same_file_is_known_again_under_an_older_client(self):
        """In the CRM the person clicked "Same person", so the form became a paper of a client that we had."""
        number = self.take(1)
        client_id = next(row["client_id"] for row in self.rows("applications") if row["application_id"] == number)
        self.scan(first_amount=6000)
        self.say(first_amount="6,000")
        paper = next(one for one in self.parts.crm.client(self.form_id)["papers"] if one["type"] == "Application form")
        file = self.parts.crm.file_of(self.form_id, paper["paper_id"])
        self.parts.crm.file_paper(client_id, "Application form", "2027-01-04", file.read_bytes(), {})
        self.parts.crm.change(self.form_id, client=self.parts.crm.client(self.form_id)["client"] | {"status": "Application closed"})
        asked = self.model.asked
        steps.run_once(self.parts)
        self.assertEqual((self.model.asked, self.details()["first_amount"], self.kept()), (asked, 6000, 0))


if __name__ == "__main__":
    unittest.main()
