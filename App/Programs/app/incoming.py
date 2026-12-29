"""The folder "incoming": a file that is saved there is added without a person. The CRM looks every minute."""
import threading
import time
from pathlib import Path

from app import files, saves
from app.intake import INCOMING
from app.pages import day
from app.rules import stamp

EVERY = 60  # seconds
STILL_WRITING = 1.5  # seconds. A file that changed so shortly ago may not be complete


class Incoming:
    def __init__(self, intake, folder, clock=time.time):
        self.intake, self.folder, self.clock = intake, Path(folder), clock
        self.refused = self.folder / "not added"
        self.folder.mkdir(parents=True, exist_ok=True)

    def look(self):
        """Adds each file, and takes it out of the folder. A file that is refused goes to the folder "not added", and the page "Added papers" says why."""
        for file in sorted(one for one in self.folder.iterdir() if one.is_file() and not one.name.startswith((".", "~"))):
            try:
                if not self._complete(file):
                    continue
                data = saves.read(file)[:files.largest() + 1] if file.stat().st_size <= files.largest() else b"x" * (files.largest() + 1)
                try:
                    self.intake.add(file.name, data, INCOMING, stamp(self.clock()), day)
                except files.NotReadable as problem:
                    self.intake.refuse(file.name, INCOMING, stamp(self.clock()), str(problem))
                    self._set_aside(file)
                else:
                    saves.delete(file)  # the CRM keeps its own copy
            except OSError as error:  # another program still uses it. The next look tries again
                print(f"The file {file.name} in incoming could not be opened yet: {type(error).__name__}")

    def _complete(self, file):
        before = file.stat()
        if time.time() - before.st_mtime < STILL_WRITING:
            time.sleep(STILL_WRITING)
        now = file.stat()
        return (before.st_size, before.st_mtime) == (now.st_size, now.st_mtime)

    def _set_aside(self, file):
        self.refused.mkdir(exist_ok=True)
        place, n = self.refused / file.name, 1
        while place.exists():
            n += 1
            place = self.refused / f"{file.stem} ({n}){file.suffix}"
        saves.rename(file, place)

    def start(self, *also):
        """also: what else is tried again every minute."""
        def work():
            while True:
                for one in (self.look, *also):
                    try:
                        one()
                    except Exception as error:  # the next minute tries it again
                        print(f"The look into the folder incoming failed: {type(error).__name__}: {error}")
                time.sleep(EVERY)
        threading.Thread(target=work, daemon=True).start()
