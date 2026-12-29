"""The fixed checks in the test report, and what waits for another tool."""
import re

import run_on_copy
from helpers import PROJECT, unittest

from app import fixedchecks


class TheFixedChecks(unittest.TestCase):
    def test_all_of_the_specification_but_the_three_for_later(self):
        numbers = [int(number[1:]) for number, _, _ in fixedchecks.listed()]
        self.assertEqual(sorted(numbers), [number for number in range(1, 82) if number not in (70, 74, 76)])
        self.assertNotRegex(str(fixedchecks.listed()), r"\*\*|`")

    def test_each_one_has_a_code_test_or_waits(self):
        named = run_on_copy._checks_of(PROJECT, [file.stem for file in (PROJECT / "code-tests").glob("test_*.py")])
        self.assertEqual([number for number in [one[0] for one in fixedchecks.tested_here()] + sorted(fixedchecks.HALF_TESTED) if number not in named], [])

    def test_what_waits_is_never_among_the_passed_ones(self):
        marks = fixedchecks.marks({"checks": {f"G{number}": [1, 1] for number in range(1, 82)}}, "x")
        self.assertFalse({"G1", "G9", "G10", "G11", "G28", "G46", "G49", "G64", "G66"} & {one["no"] for one in marks})
        self.assertEqual((len(marks), {one["parts"][0]["state"] for one in marks}), (69, {"Right"}))

    def test_a_half_tested_check_with_a_failed_test_fails(self):
        """C52: the other half waits for the CRM or the AML agent, but a mistake in this half must be seen."""
        checks = {f"G{number}": [1, 1] for number in range(1, 82)}
        for number in "G9", "G10", "G46", "G49", "G64", "G66":
            marks = {one["no"]: one["parts"][0]["state"] for one in fixedchecks.marks({"checks": checks | {number: [1, 2]}}, "x")}
            self.assertEqual((len(marks), marks.pop(number), set(marks.values())), (70, "Wrong", {"Right"}))
            self.assertIn(number, fixedchecks.ABOUT_AML)
        self.assertIn(("G46", "Wrong"), [(one["no"], one["parts"][0]["state"]) for one in fixedchecks.marks({"checks": {number: tests for number, tests in checks.items() if number != "G46"}}, "x")])

    def test_a_check_with_one_failed_test_or_without_a_test_has_not_passed(self):
        marks = {one["no"]: one["parts"][0] for one in fixedchecks.marks({"checks": {"G2": [2, 3], "G3": [2, 2]}}, "x")}
        self.assertEqual([(marks[number]["state"], marks[number]["ours"]) for number in ("G2", "G3", "G4")],
                         [("Wrong", "2 of 3 code tests passed"), ("Right", "2 of 2 code tests passed"), ("Wrong", "No code test names this check")])

    def test_the_ask_box_of_the_crm_is_named_for_each_check_that_needs_it(self):
        """A check in the specification that names the Ask box, a question to it or a spreadsheet, waits for the CRM."""
        needs_it = {number for number, check, expected in fixedchecks.listed() if re.search(r"Ask box|spreadsheet of|in a spreadsheet|and a spreadsheet", f"{check} {expected}")}
        self.assertLessEqual(needs_it, fixedchecks.OTHERS)


if __name__ == "__main__":
    unittest.main()
