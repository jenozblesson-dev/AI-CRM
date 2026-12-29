"""A file that Windows refuses for a moment (app/saves.py)."""
import ast
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import PROJECT

from app import saves


def refusal(number):
    error = PermissionError(13, "used by another program")
    error.winerror = number
    return error


class SavesTest(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.folder = Path(place.name)
        self.addCleanup(saves._notes.clear)
        patch = mock.patch.multiple(saves, LONGEST=0.2, PAUSE=0.01)
        patch.start()
        self.addCleanup(patch.stop)

    def test_it_writes_reads_renames_and_deletes(self):
        saves.write(self.folder / "a.json", b"one")
        saves.write(self.folder / "a.json", b"two")
        self.assertEqual((saves.read(self.folder / "a.json"), [file.name for file in self.folder.iterdir()]), (b"two", ["a.json"]))
        saves.rename(self.folder / "a.json", self.folder / "b.json")
        saves.delete(self.folder / "b.json")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_it_tries_again_and_leaves_no_note_when_it_works(self):
        for number in (5, 32, 33):
            do = mock.Mock(side_effect=[refusal(number), refusal(number), "done"])
            self.assertEqual(saves._with_tries(do, self.folder / "a"), "done")
        self.assertEqual(saves.refused(self.folder), [])

    def test_after_all_tries_the_error_goes_on_and_a_note_stays(self):
        with self.assertRaises(PermissionError):
            saves._with_tries(mock.Mock(side_effect=refusal(32)), self.folder / "a")
        self.assertEqual((len(saves.refused(self.folder)), saves.refused(self.folder / "other")), (1, []))

    def test_any_other_error_goes_on_at_once(self):
        for error in (FileNotFoundError(2, "gone"), refusal(112), OSError(28, "full")):
            do = mock.Mock(side_effect=error)
            with self.assertRaises(OSError):
                saves._with_tries(do, self.folder / "a")
            self.assertEqual(do.call_count, 1)
        self.assertEqual(saves.refused(self.folder), [])

    def test_no_other_code_of_the_app_saves_renames_or_deletes_a_file(self):
        """other_tool.py runs in the program of another tool, and only copies its data into a folder that is thrown away."""
        found = []
        for file in sorted((PROJECT / "app").glob("*.py")):
            if file.name in ("saves.py", "other_tool.py"):
                continue
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    name, owner = node.func.attr, getattr(node.func.value, "id", "")
                    if name in ("write_text", "write_bytes", "unlink", "rename", "rmtree", "copyfile", "copytree") and owner != "saves" or name == "replace" and len(node.args) == 1:
                        found.append(f"{file.name}:{node.lineno} {name}")
        self.assertEqual([one for one in found if "datetime" not in one], [])


if __name__ == "__main__":
    unittest.main()
