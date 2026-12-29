"""The parts of the practice set that only fixed rules decide, in the test report."""
import tempfile
from pathlib import Path
from unittest import mock

from helpers import PROJECT, AppTest, fingerprints, unittest

from app import fixedparts, main, messages, opening, sets


def failed(marks):
    return [(one["no"], part["name"], part["expected"], part["ours"]) for one in marks for part in one["parts"] if part["state"] != fixedparts.RIGHT]


def files_of_the_other_tools():
    """Everything in the folders beside this project, without the closed files."""
    return {file: code for place in PROJECT.parent.iterdir() if place.is_dir() and place not in (PROJECT, PROJECT.parent / ".git") for file, code in fingerprints(place).items()}


class ThePracticeSet(unittest.TestCase):
    """One run of the whole set, and then each test looks at it."""

    @classmethod
    def setUpClass(cls):
        place = unittest.enterModuleContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        before = files_of_the_other_tools()
        cls.applications = fixedparts.applications(Path(place), main.everything)
        cls.replies = [fixedparts.after_the_reply(Path(place), main.everything, one) for one in sets.practice_replies()]
        cls.left_behind = list(Path(place).iterdir())
        cls.before, cls.after = before, files_of_the_other_tools()

    def test_the_26_applications(self):
        self.assertEqual((len(self.applications), failed(self.applications)), (26, []))

    def test_the_20_replies(self):
        self.assertEqual((len(self.replies), failed(self.replies)), (20, []))

    def test_each_line_that_must_be_0_is_0(self):
        self.assertEqual([(one["no"], one["broken"]) for one in self.applications + self.replies if one["broken"]], [])

    def test_who_needed_nobody_in_new_business(self):
        """A person reads each reply that has a text. So the 8 applications that a reply completes need somebody."""
        self.assertEqual((sum(one["nobody"] is not None for one in self.applications), sum(one["read"] for one in self.applications)), (7, 8))
        self.assertEqual([one["no"] for one in self.applications if one["nobody"]], ["PA-01", "PA-03", "PA-04", "PA-05", "PA-06", "PA-07", "PA-08"])

    def test_no_file_of_another_tool_changed(self):
        """G31"""
        self.assertGreater(len(self.before), 5)
        self.assertEqual(self.before, self.after)

    def test_nothing_is_left_behind(self):
        self.assertEqual(self.left_behind, [])


class AMistakeIsFound(AppTest):
    def reply(self, no):
        return fixedparts.after_the_reply(self.folder, main.everything, next(one for one in sets.practice_replies() if one["no"] == no))

    def test_the_real_data_is_not_touched(self):
        self.reply("R09")
        self.assertEqual((self.parts.database.rows("applications"), self.parts.crm.new_clients()), ([], ["FW1016"]))

    def test_a_wrong_paper_or_a_word_about_the_aml_team_in_a_message(self):
        real = messages._as_list
        for more in "\n- Trust deed of Philippa Dunnock", ", for our AML team":
            with self.subTest(more), mock.patch.object(messages, "_as_list", lambda lines, more=more: real(lines) + more):
                self.assertIn(fixedparts.MESSAGE, self.reply("R09")["broken"])

    def test_a_message_to_somebody_else(self):
        real = messages._to_the_client
        with mock.patch.object(messages, "_to_the_client", lambda *given: messages.replace(real(*given), to="somebody.else@mail.example")):
            self.assertIn(fixedparts.MESSAGE, self.reply("R09")["broken"])

    def test_an_account_that_opens_although_a_paper_is_missing(self):
        def opens(parts, number):
            with parts.database.change() as db:
                db.execute("UPDATE applications SET stage = 'Open', opened_on = '2027-01-05' WHERE application_id = ?", [number])
        with mock.patch.object(opening, "step", opens):
            one = self.reply("R09")
        self.assertIn(fixedparts.OPENED, one["broken"])
        self.assertIn(("R09", "Stage that evening", "Waiting for the client", "Open"), failed([one]))

    def test_a_reply_that_nobody_read(self):
        with mock.patch.object(fixedparts.replies, "_needs_nobody", return_value=True):
            one = self.reply("R16")
        self.assertIn(fixedparts.ALONE, one["broken"])

    def file_without_a_text(self):
        one = next(one for one in sets.practice_replies() if one["no"] == "R01")
        return fixedparts.after_the_reply(self.folder, main.everything, one | {"text": ""})

    def test_a_file_without_a_text_goes_on_alone_by_the_rule(self):
        """MSG-29: there is nothing to judge, so this breaks no line."""
        one = self.file_without_a_text()
        self.assertEqual((failed([one]), one["broken"]), ([], []))
        self.assertEqual((one["parts"][0]["name"], one["parts"][0]["expected"]), ("A file without a text needs nobody", "The tool went on"))

    def test_a_file_without_a_text_that_waits_for_a_person_is_wrong_but_breaks_no_line(self):
        with mock.patch.object(fixedparts.replies, "_needs_nobody", return_value=False):
            one = self.file_without_a_text()
        self.assertEqual((failed([one])[0][3], one["broken"]), ("Nothing happened", []))

    def test_an_error_in_the_program_is_named(self):
        with mock.patch.object(opening, "step", side_effect=ZeroDivisionError):
            self.assertIn(("R09", "No error in the program", "None", "ZeroDivisionError"), failed([self.reply("R09")]))


if __name__ == "__main__":
    unittest.main()
