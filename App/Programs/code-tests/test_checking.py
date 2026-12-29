"""Every name, date and number in an answer must be in the rows found."""
import unittest

from helpers import PROJECT  # noqa: F401  (finds the app)

from app import checking

NAMES = {"harriet", "colwell", "colin", "strathdee", "morag", "kinloch"}
ROWS = "Withdrawals of Harriet Colwell (FW1001). W012 | Harriet Colwell | 16,500 | 24 November 2026 | 07700 900101 | Investment Account | 11:20"


class CheckingTest(unittest.TestCase):
    def right(self, answer, number=None):
        return checking.fits(answer, ROWS, number, NAMES)

    def test_what_is_in_the_rows_is_allowed(self):
        for answer in ("Harriet Colwell asked for 16,500 pounds on 24 November 2026.", "She asked for £16500.", "It was on 24 November.", "Harriet's withdrawal is W012, approved at 11:20.",
                       "It came from an Investment Account.", "The phone number is 07700 900101.", "There is one withdrawal."):
            self.assertTrue(self.right(answer), answer)

    def test_what_is_not_in_the_rows_is_refused(self):
        for answer in ("Harriet Colwell asked for 16,600 pounds.", "Colin Strathdee asked for it.", "Colin asked for it.", "It was on 25 November 2026.", "It was on 24 October 2026.", "It was in 2025.",
                       "There are three withdrawals.", "It is W013.", "She lives in Marlow Sands.", "It was on 2026-11-25.", "It is 16.5 pounds."):
            self.assertFalse(self.right(answer), answer)

    def test_the_number_that_the_code_worked_out_must_be_in_the_answer(self):
        self.assertTrue(self.right("28 clients have one.", 28))
        self.assertTrue(self.right("Three clients have one.", 3))
        self.assertTrue(self.right("The average is about 48 seconds.", 47.8))
        self.assertFalse(self.right("Many clients have one.", 28))

    def test_an_empty_answer_is_refused(self):
        self.assertFalse(self.right("  "))

    def test_several_days_of_one_month(self):
        rows = "Promised for 2 December 2026, 4 December 2026, 9 December 2026."
        self.assertTrue(checking.fits("It was promised for 2, 4 and 9 December 2026.", rows, None, set()))
        self.assertTrue(checking.fits("It was promised for 2 and 4 December.", rows, None, set()))
        self.assertFalse(checking.fits("It was promised for 2, 5 and 9 December 2026.", rows, None, set()))


if __name__ == "__main__":
    unittest.main()
