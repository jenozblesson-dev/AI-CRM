"""Plays a file that Windows refuses, for the code tests. The time of the tries is played too, so that no test waits."""
import os
from contextlib import contextmanager
from unittest import mock

from app import files


def as_windows_says(number=32):
    error = PermissionError(13, "The process cannot access the file because it is being used by another process")
    error.winerror = number
    return error


class Played:
    def __init__(self, kind, seconds, when, error, times):
        self.kind, self.seconds, self.when, self.error, self.times = kind, seconds, when, error, times
        self.now, self.until, self.refused = 0.0, None, 0

    def sleep(self, seconds):
        self.now += seconds

    def once(self, work, file, kind):
        if kind == self.kind and self.when(file) and self.times and self.until is None:
            self.until = self.now + self.seconds
        if self.until is not None and kind == self.kind and self.when(file):
            if self.now < self.until or self.now == self.until and self.seconds == 0:
                self.refused += 1
                if self.seconds == 0:
                    self._over()
                raise self.error
            self._over()
        return work()

    def _over(self):
        self.until, self.times = None, self.times - 1


@contextmanager
def refused(kind, seconds=files.LONGEST + 0.4, when=lambda file: True, error=None, times=1):
    """The first file of this kind for which "when" is true is refused for so many seconds. times: how often this happens. With 0 seconds the error comes once.
    Nothing of it stays in the notes of this program, because no real file was refused."""
    before, played = list(files.noted), Played(kind, seconds, when, error or as_windows_says(), times)
    with mock.patch.object(files, "_once", played.once), mock.patch.object(files, "_sleep", played.sleep), mock.patch.object(files, "_clock", lambda: played.now):
        try:
            yield played
        finally:
            files.noted[:] = before


ON_WINDOWS = os.name == "nt"
