"""The stand-in for the AML agent gives a prepared answer, and only one of the 4 answers."""
import tempfile
from pathlib import Path

import unittest

import helpers  # noqa: F401  (puts the app on the path)
from app import aml


class StandInForTheAmlAgent(unittest.TestCase):
    def setUp(self):
        self.agent = aml.StandIn({"FW3001": [{"answer": "Approved", "approval_number": "TEST-01"}],
                                  "FW3025": [{"answer": "More papers needed", "papers": ["Source of wealth evidence"]}, {"answer": "Approved", "approval_number": "TEST-25"}]})

    def test_a_client_without_a_prepared_answer_is_never_approved(self):
        self.agent.take({"client_id": "FW1016", "pass_number": 1})
        self.assertEqual(self.agent.answer("FW1016"), aml.Answer("Being checked", 1))

    def test_gives_the_prepared_answer_only_after_it_has_the_case(self):
        with self.assertRaises(aml.NoCase):
            self.agent.answer("FW3001")
        self.agent.take({"client_id": "FW3001", "pass_number": 1})
        self.assertEqual(self.agent.answer("FW3001"), aml.Answer("Approved", 1, approval_number="TEST-01"))

    def test_the_next_answer_comes_when_the_case_is_passed_on_again(self):
        self.agent.take({"client_id": "FW3025", "pass_number": 1})
        self.assertEqual(self.agent.answer("FW3025").papers, ("Source of wealth evidence",))
        self.agent.take({"client_id": "FW3025", "pass_number": 1, "papers": 1})
        self.assertEqual(self.agent.answer("FW3025").answer, "More papers needed", "The same number again is only an update")
        for number in 2, 3:
            self.agent.take({"client_id": "FW3025", "pass_number": number})
            self.assertEqual((self.agent.answer("FW3025").answer, self.agent.answer("FW3025").pass_number), ("Approved", number))

    def test_it_can_give_an_answer_from_before_the_last_pass(self):
        """For G61."""
        self.agent.prepare("FW3001", [{"answer": "Approved", "approval_number": "TEST-01", "pass_number": 1}])
        self.agent.take({"client_id": "FW3001", "pass_number": 2})
        self.assertEqual(self.agent.answer("FW3001").pass_number, 1)

    def test_a_test_copy_keeps_the_answers_and_nothing_of_a_case(self):
        with tempfile.TemporaryDirectory() as place:
            file = Path(place) / "aml.json"
            aml.StandIn({"FW3001": [{"answer": "Phone the AML team"}]}, file).take({"client_id": "FW3001", "client": "Tamsin", "pass_number": 1})
            self.assertEqual(aml.StandIn(file=file).answer("FW3001").answer, "Phone the AML team")
            self.assertNotIn("Tamsin", file.read_text(encoding="utf-8"))

    def test_an_answer_that_is_not_one_of_the_4_is_refused(self):
        for wrong in ({"answer": "On hold"}, {"answer": "Approved"}, {"answer": "Approved", "approval_number": "1", "rating": "High"},
                      {"answer": "Being checked", "reason": "possible match"}, {"answer": "More papers needed"}, {"answer": "Being checked", "approval_number": "7"}):
            with self.subTest(wrong), self.assertRaises(aml.NotAllowed):
                aml.read_answer(wrong | {"pass_number": 1})

    def test_an_answer_without_the_number_of_the_pass_is_refused(self):
        for more in {}, {"pass_number": None}, {"pass_number": "1"}, {"pass_number": 0}:
            with self.subTest(more), self.assertRaises(aml.NotAllowed):
                aml.read_answer({"answer": "Being checked"} | more)


if __name__ == "__main__":
    unittest.main()
