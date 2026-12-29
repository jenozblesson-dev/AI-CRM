"""The test copy: the 26 practice applications in a folder of its own, with a clock that can be moved.

Only this file moves a date. The real data stays on the day of the company, 4 January 2027.
"""
import logging
import threading
from datetime import date, timedelta
from pathlib import Path

from app import files, pages, steps, testruns

DATE = "date.txt"


class NotLater(Exception):
    """The clock only goes forward."""


class TestCopy:
    __test__ = False  # not a code test

    def __init__(self, folder, make):
        """make(folder): the whole app with its data in this folder."""
        self.folder, self.make = Path(folder), make
        self.in_background = True
        self.working, self.problem = False, None
        self._lock = threading.Lock()

    @property
    def exists(self):
        return (self.folder / DATE).exists()

    def today(self):
        return date.fromisoformat(files.read_text(self.folder / DATE, files.CLOCK))

    def parts(self):
        parts = self.make(self.folder)
        parts.today, parts.read = self.today, testruns.read_right
        return parts

    def fill(self):
        """Starts again with the 26 applications, on the day of the company. The forms hold the right answers, so no AI model is needed."""
        self._start(self._fill)

    def move_to(self, day):
        """Each day in between has its turn, as it would with the app running."""
        if day <= self.today():
            raise NotLater(day)
        self._start(lambda: self._move(day))

    def _start(self, work):
        with self._lock:
            if self.working:
                return
            self.working, self.problem = True, None
        if self.in_background:
            threading.Thread(target=self._do, args=[work], daemon=True).start()
        else:
            self._do(work)

    def _do(self, work):
        try:
            work()
        except Exception as problem:
            logging.exception("The test copy stopped")
            self.problem = f"The test copy stopped: {type(problem).__name__}: {problem}"
        finally:
            self.working = False

    def _fill(self):
        if self.folder.exists():
            files.delete_folder(self.folder, files.CLOCK)
        parts = self.make(self.folder)
        testruns.add_all(parts.crm, parts.aml)
        self._set(parts.today())
        steps.run_once(self.parts())

    def _move(self, day):
        parts = self.parts()
        while self.today() < day:
            self._set(self.today() + timedelta(1))
            try:
                steps.run_once(parts)
            except ExceptionGroup:  # as with the app running: the others go on, and this client is tried again on the next day
                logging.exception("Something went wrong in the test copy on %s", self.today())
                self.problem = self.problem or f"Something went wrong on {pages.day(self.today().isoformat())} and was tried again on the next day. The log says what."

    def _set(self, day):
        files.save(self.folder / DATE, day.isoformat(), files.CLOCK)
