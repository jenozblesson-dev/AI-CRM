"""TST-07, first two points: each step with a file is tried again, and only a file that Windows refused counts as refused."""
import ctypes
import re
import tempfile
import threading
from pathlib import Path
from unittest import mock

from helpers import PROJECT, unittest
from refused import ON_WINDOWS, as_windows_says, refused

from app import files


class AFile(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(place.cleanup)
        self.folder = Path(place.name)
        self.file = self.folder / "record.json"
        files.save(self.file, "before", files.RECORD)

    def words(self):
        return self.file.read_text(encoding="utf-8")

    def test_it_is_tried_again_for_10_seconds(self):
        for seconds in 0.01, 3, 9.9:
            with self.subTest(seconds), refused(files.RECORD, seconds) as played, files.watch(self.folder) as found:
                files.save(self.file, f"after {seconds}", files.RECORD)
                self.assertGreater(played.refused, 0)
                self.assertEqual((self.words(), found), (f"after {seconds}", []))

    def test_each_step_stops_with_held_and_leaves_a_note(self):
        steps = {"save": lambda: files.save(self.file, "after", files.RECORD), "read": lambda: files.read(self.file, files.RECORD), "copy": lambda: files.copy(self.file, self.folder / "two", files.RECORD),
                 "delete": lambda: files.delete(self.file, files.RECORD), "make a folder": lambda: files.make_folder(self.folder / "new", files.RECORD), "delete a folder": lambda: files.delete_folder(self.folder, files.RECORD)}
        for name, step in steps.items():
            for number in files.HELD:
                with self.subTest(name, number=number), refused(files.RECORD, error=as_windows_says(number)), files.watch(self.folder) as found:
                    with self.assertRaises(files.Held) as stopped:
                        step()
                    self.assertEqual([one["kind"] for one in found], [files.RECORD])
                    self.assertNotIn("record.json", f"{stopped.exception}{found}")
                    self.assertGreaterEqual(files._clock(), files.LONGEST)
        self.assertEqual((self.words(), sorted(one.name for one in self.folder.iterdir())), ("before", ["record.json"]))

    def test_the_whole_file_or_nothing(self):
        with refused(files.RECORD, when=lambda file: file == self.file), self.assertRaises(files.Held):
            files.save(self.file, "after", files.RECORD)
        self.assertEqual(self.words(), "before")

    def test_every_other_error_comes_at_once_and_leaves_no_note(self):
        for error in as_windows_says(19), as_windows_says(1), OSError(28, "The disk is full"):
            with self.subTest(error), refused(files.RECORD, 0, error=error) as played, files.watch(self.folder) as found:
                with self.assertRaises(OSError):
                    files.save(self.file, "after", files.RECORD)
                self.assertEqual((found, played.refused, played.now), ([], 1, 0))
        with self.assertRaises(FileNotFoundError):
            files.read(self.folder / "nothing")

    @unittest.skipIf(ON_WINDOWS, "Windows is asked for its number here. The next test plays its answer")
    def test_without_a_number_of_windows_the_error_comes_at_once(self):
        with refused(files.RECORD, 0, error=PermissionError(13, "no number")) as played, files.watch(self.folder) as found, self.assertRaises(PermissionError):
            files.save(self.file, "after", files.RECORD)
        self.assertEqual((found, played.refused, played.now), ([], 1, 0))

    def test_a_file_that_is_free_again_when_windows_is_asked(self):
        """Python gives no number for a file that could not be opened. When Windows says that it is free by then, the next try works."""
        with mock.patch.object(files, "_what_windows_says", return_value=files.FREE_AGAIN), refused(files.RECORD, 0, error=PermissionError(13, "no number")) as played, files.watch(self.folder) as found:
            files.save(self.file, "after", files.RECORD)
        self.assertEqual((self.words(), found, played.refused), ("after", [], 1))

    def test_a_file_of_another_folder_leaves_no_note_for_this_run(self):
        with refused(files.RECORD), files.watch(self.folder / "run") as found, self.assertRaises(files.Held):
            files.save(self.file, "after", files.RECORD)
        self.assertEqual(found, [])

    def test_a_played_refusal_leaves_nothing_in_the_notes_of_the_program(self):
        before = list(files.noted)
        with refused(files.RECORD):
            with self.assertRaises(files.Held):
                files.read(self.file, files.RECORD)
            self.assertEqual(len(files.noted), len(before) + 1)
        self.assertEqual(files.noted, before)

    def test_a_folder_that_nothing_needs_stops_no_work(self):
        with refused("a folder that is not needed any more"), files.watch(self.folder) as found:
            files.clean_up(self.folder)
        self.assertEqual((found, self.folder.exists()), ([], False))

    def test_every_part_of_the_tool_uses_it(self):
        """No other file of the program saves, copies, renames or deletes, and none opens a client's paper by itself."""
        by_itself = re.compile(r"\.write_(?:text|bytes)\(|\.unlink\(|\.rename\(|os\.(?:replace|remove|rename)\(|shutil\.(?!which)\w+\(|(?<![.\w])open\([^)]*[\"'][wax]b?[\"']|FileResponse|\.mkdir\(")
        for file in [*(PROJECT / "app").glob("*.py"), *(PROJECT / "code-tests" / name for name in ("run_on_copy.py", "rehearsal.py"))]:
            if file.name != "files.py":
                self.assertEqual(by_itself.findall(file.read_text(encoding="utf-8")), [], file.name)
        for name in "form.py", "unusual.py":
            self.assertNotRegex((PROJECT / "app" / name).read_text(encoding="utf-8"), r"(PdfReader|Image\.open|Path)\(file\)[.\])]*(read_bytes|pages|$)", name)

    @unittest.skipUnless(ON_WINDOWS, "Only Windows can refuse a real file")
    def test_a_file_that_windows_really_refuses(self):
        windows = ctypes.WinDLL("kernel32", use_last_error=True)
        windows.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        windows.CreateFileW.restype, windows.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        for name, step in {"read": lambda: files.read(self.file, files.RECORD), "save": lambda: files.save(self.file, "after", files.RECORD)}.items():
            with self.subTest(name):
                held, before = windows.CreateFileW(str(self.file), 0x80000000, 0, None, 3, 0x80, None), list(files.noted)
                self.assertNotEqual(held, ctypes.c_void_p(-1).value)
                try:
                    with mock.patch.object(files, "LONGEST", 1), files.watch(self.folder) as found, self.assertRaises(files.Held):
                        step()
                    self.assertEqual(len(found), 1)
                    release = threading.Timer(1, windows.CloseHandle, [held])
                    release.start()
                    step()  # goes on by itself as soon as the file is free
                    release.join()
                    held = None
                finally:
                    files.noted[:] = before
                    if held:
                        windows.CloseHandle(held)


if __name__ == "__main__":
    unittest.main()
