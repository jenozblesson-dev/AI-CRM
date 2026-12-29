"""Every save, copy, rename and delete of a file goes through here, and so does opening a client's paper ("If the laptop or the AI model stops in the middle").

Windows can refuse a file for a moment, when another program has it open. So this code tries again for up to 10 seconds. When Windows still refuses, it keeps a note for the final test, and the error goes on.
Only the three errors below count. Any other error goes on at once, without a note.
"""
import threading
import time
from datetime import datetime
from pathlib import Path

REFUSED = {5, 32, 33}  # Windows: access denied, another program has the file open, another program has locked a part of it
LONGEST = 10.0  # seconds
PAUSE = 0.1  # seconds between two tries

_notes, _one_at_a_time = [], threading.Lock()  # [(when, the file)] since the app was started


def _with_tries(do, file):
    end = time.monotonic() + LONGEST
    while True:
        try:
            return do()
        except OSError as error:
            if getattr(error, "winerror", None) not in REFUSED:
                raise
            if time.monotonic() >= end:
                with _one_at_a_time:
                    _notes.append((datetime.now().isoformat(timespec="seconds"), Path(file).resolve()))
                raise
        time.sleep(PAUSE)


def read(file):
    return _with_tries(Path(file).read_bytes, file)


def write(file, data):
    """Under another name first, so that nobody ever sees a half-written file."""
    file = Path(file)
    part = file.with_name(f"{file.name}.part")
    _with_tries(lambda: part.write_bytes(data), file)
    _with_tries(lambda: part.replace(file), file)


def rename(file, to):
    _with_tries(lambda: Path(file).replace(to), to)


def delete(file):
    _with_tries(Path(file).unlink, file)


def refused(*folders):
    """When a file in one of these folders was refused, after all tries. No name of a file is given."""
    folders = [Path(folder).resolve() for folder in folders]
    with _one_at_a_time:
        return [when for when, file in _notes if any(file.is_relative_to(folder) for folder in folders)]
