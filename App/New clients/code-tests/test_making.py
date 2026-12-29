"""The maker of the sets: it names mistakes in the two lists by number and part only, so that a hidden set stays hidden."""
import sys
import tempfile
from pathlib import Path

from helpers import PROJECT, unittest

MAKING = PROJECT / "tests" / "making"


class AHiddenSet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MAKING))
        cls.addClassCleanup(sys.path.remove, str(MAKING))
        try:
            import make_practice
        except ImportError as missing:  # only the maker needs numpy and pypdfium2
            raise unittest.SkipTest("The maker of the sets cannot start here. It needs numpy, pypdfium2 and the drawing program of the CRM") from missing
        cls.maker = make_practice

    def printed(self, more_applications="", more_replies=""):
        """What a run prints when these lines stand at the end of the two lists."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
            for name, more in ("applications", more_applications), ("replies", more_replies):
                Path(place, f"{name}.py").write_text((MAKING / f"{name}.py").read_text(encoding="utf-8") + "\n" + more, encoding="utf-8")
            return self.maker.main(Path(place), Path(place) / "out")

    def test_a_missing_part_is_named_by_number_only(self):
        self.assertEqual(self.printed('del APPLICATIONS[2]["nobody"]', 'del REPLIES[4]["after"]'), ['Application 3: "nobody" is not there', 'Reply 5: "after" is not there', 'Application 3: "nobody" cannot be used', 'Reply 5: "after" cannot be used'])

    def test_a_part_that_cannot_be_used(self):
        for more, part in (('APPLICATIONS[0]["look"] = "upside down"', "look"), ('APPLICATIONS[0]["first_day"] = "Tamsin"', "first_day"), ('APPLICATIONS[0]["messages"] = [("M9", "2027-01-04", BY_ITSELF)]', "messages"),
                           ('APPLICATIONS[0]["missing"] = [("", "Photo ID", "lost", None, FIRST_CHECK)]', "missing")):
            self.assertEqual(self.printed(more), [f'Application 1: "{part}" cannot be used'])
        for more, part in (('REPLIES[0]["day"] = "Tuesday"', "day"), ('REPLIES[0]["application"] = 99', "application"), ('REPLIES[0]["kinds"] = [(PAPERS, "This is not in the email")]', "kinds"),
                           ('REPLIES[0]["new_details"] = [("", "Shoe size", "44")]', "new_details")):
            self.assertEqual(self.printed("", more), [f'Reply 1: "{part}" cannot be used'])

    def test_an_error_names_only_its_place_and_its_kind(self):
        [line] = self.printed('raise ValueError("Tamsin Orchardleigh")')
        self.assertRegex(line, r"^It stopped at applications\.py, line \d+: ValueError$")

    def test_the_final_set_is_never_in_the_repository(self):
        self.assertIn("/New clients/tests/final/", (PROJECT.parent / ".gitignore").read_text(encoding="utf-8").splitlines()) if (PROJECT.parent / ".gitignore").exists() else self.skipTest("This is a copy without the file .gitignore")


if __name__ == "__main__":
    unittest.main()
