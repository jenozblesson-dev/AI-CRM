"""Every save, copy, rename and delete of a file goes through here, and so does the opening of a client's paper.

Windows can refuse a file for a moment, when another program has it open, such as a virus scanner. That says nothing about the file. So each step is tried again
for some seconds. If it is still refused, the work stops with Held and is tried again later. Held is never "this file is missing" or "this file cannot be read".
"""
import ctypes
import os
import shutil
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

LONGEST = 10  # seconds for all tries of one step
FIRST_WAIT, LONGEST_WAIT = 0.05, 0.5
HELD = 5, 32, 33  # what Windows says: no access, used by another program, a part of it is locked
FREE_AGAIN = 0
ENDED_BY_A_REFUSAL = 75  # how a program of the code tests ends when it had to stop for this
PAPER, RECORD, OF_THE_AML_AGENT, RESULTS, LOOK, OF_THE_POLICY_ADMIN = "a client's paper", "a client's record in the stand-in for the CRM", "the file of the stand-in for the AML agent", "the results of the test", "the look of the pages", "the file of the stand-in for the policy admin system"
PICTURE, LETTER, CLOCK, OF_THE_SET, OF_THE_CODE_TESTS, REGISTER = "a picture of a form", "a letter", "the clock of the test copy", "a file of the test set", "a file of the code tests", "a register"

_clock, _sleep = time.monotonic, time.sleep
_one_save = threading.RLock()  # two parts of this program never replace a file together
_watching = []  # [(folders, what was refused there)]
noted = []  # each refused file of this program, for the code tests


class Held(Exception):
    """Another program still holds the file after all tries. It names only the kind of file."""

    def __init__(self, kind):
        super().__init__(f"Another program holds this file: {kind}")
        self.kind = kind


@contextmanager
def watch(*folders):
    """Gives a list that gets the time and the kind of each file in these folders that stayed refused, also when another part of the program goes on after it."""
    one = [Path(folder).resolve() for folder in folders], []
    _watching.append(one)
    try:
        yield one[1]
    finally:
        _watching[:] = [other for other in _watching if other is not one]


def tried(work, file, kind, writes=False, note=True):
    """Does this one step, and tries it again while Windows refuses the file."""
    began, wait = _clock(), FIRST_WAIT
    while True:
        try:
            return _once(work, file, kind)
        except PermissionError as error:
            if _what_windows_says(error, file, writes) not in (*HELD, FREE_AGAIN):
                raise
        if _clock() - began >= LONGEST:
            if note:
                _note(file, kind)
            raise Held(kind)
        _sleep(wait)
        wait = min(2 * wait, LONGEST_WAIT)


def _once(work, file, kind):
    return work()


def _what_windows_says(error, file, writes):
    """The number of Windows for this error. Python does not give it when a file could not be opened, so Windows is asked again. None on another system."""
    if getattr(error, "winerror", None) is not None or os.name != "nt":
        return getattr(error, "winerror", None)
    windows = ctypes.WinDLL("kernel32", use_last_error=True)
    windows.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    windows.CreateFileW.restype, windows.CloseHandle.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    to_read, to_write, shared, only_if_there, always, plain = 0x80000000, 0x40000000, 3, 3, 4, 0x80
    opened = windows.CreateFileW(str(file), to_write if writes else to_read, shared, None, always if writes else only_if_there, plain, None)
    if opened == ctypes.c_void_p(-1).value:
        return ctypes.get_last_error()
    windows.CloseHandle(opened)
    return FREE_AGAIN


def _note(file, kind):
    one, place = {"when": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind}, Path(file).resolve()
    noted.append(one)
    for folders, found in _watching:
        if any(place.is_relative_to(folder) for folder in folders):
            found.append(one)


def also_refused(kind):
    """Another program of this run, such as the code tests, says that Windows refused a file there. The one who asks decides if the work stops."""
    for _, found in _watching:
        found.append({"when": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind})


# The steps

def read(file, kind=PAPER):
    return tried(Path(file).read_bytes, file, kind)


def read_text(file, kind):
    return read(file, kind).decode("utf-8")


def save(file, content, kind):
    """The whole file or nothing: it is written under another name first. content: bytes or words."""
    file, data = Path(file), content.encode("utf-8") if isinstance(content, str) else content
    new = file.with_name(f"{file.name}.new")
    with _one_save:
        tried(lambda: new.write_bytes(data), new, kind, writes=True)
        tried(lambda: os.replace(new, file), file, kind)


def copy(source, target, kind=PAPER):
    save(target, read(source, kind), kind)


def copy_folder(source, target, kind, leave=()):
    """leave: names, such as "*.new", that are not copied."""
    make_folder(target, kind)
    for one in Path(source).iterdir():
        if any(fnmatch(one.name, name) for name in leave):
            continue
        copy_folder(one, Path(target) / one.name, kind, leave) if one.is_dir() else copy(one, Path(target) / one.name, kind)


def delete(file, kind):
    tried(lambda: Path(file).unlink(missing_ok=True), file, kind)


def make_folder(folder, kind):
    tried(lambda: Path(folder).mkdir(parents=True, exist_ok=True), folder, kind)


def delete_folder(folder, kind):
    tried(lambda: shutil.rmtree(folder), folder, kind)


def clean_up(folder):
    """A folder that nothing needs any more. What Windows still holds after all tries stays there, and no work stops because of it."""
    try:
        tried(lambda: shutil.rmtree(folder), folder, "a folder that is not needed any more", note=False)
    except (Held, OSError):
        shutil.rmtree(folder, ignore_errors=True)
