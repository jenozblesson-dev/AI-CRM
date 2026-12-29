"""The answers of the AML agent. Until the AML agent can take cases from this tool, a stand-in gives prepared answers.

Only 4 answers exist, and nothing else is let through: no rating, match, reason, hold or name.
Each answer also has the number of the pass that it belongs to, so an answer from before the last pass can be told apart.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from app import files

CHECKING, MORE, APPROVED, PHONE = "Being checked", "More papers needed", "Approved", "Phone the AML team"
GOES_WITH = {CHECKING: None, MORE: "papers", APPROVED: "approval_number", PHONE: None}  # the one detail that belongs to an answer


class NotAllowed(Exception):
    """The answer holds something that this tool must not know."""


class NoCase(Exception):
    pass


class FilesWanted(NoCase):
    """The case is there, and these files are still missing. The check waits for them."""

    def __init__(self, papers):
        super().__init__("files are missing")
        self.papers = papers


class FileRefused(Exception):
    """The AML part can't use this file, now or later. number: 409, 413, 415 or 422."""

    def __init__(self, number):
        super().__init__(number)
        self.number = number


class NotReached(Exception):
    """The AML agent does not answer. The case waits, and the tool tries again."""


@dataclass(frozen=True)
class Answer:
    answer: str
    pass_number: int
    papers: tuple = ()
    approval_number: str = ""


def read_answer(given):
    """Checks an answer before anything of it is stored."""
    answer = given.get("answer")
    if answer not in GOES_WITH:
        raise NotAllowed("not one of the 4 answers")
    detail = GOES_WITH[answer]
    if set(given) != {"answer", "pass_number", detail} - {None} or detail and not given[detail]:
        raise NotAllowed("the answer holds other details than it should")
    number = given["pass_number"]
    if type(number) is not int or number < 1:
        raise NotAllowed("the number of the pass is not a number")
    return Answer(answer, number, tuple(given.get("papers", ())), given.get("approval_number", ""))


class StandIn:
    """prepared: {client ID: [the answer the first time, the answer the second time, ...]}. The last one stays.

    A client without a prepared answer stays at "Being checked", so nothing opens by accident. The same pass number again is an update and not a second time.
    A prepared answer can have a pass number of its own, for an answer from before the last pass.
    file: keeps the prepared answers and the last pass numbers, and nothing else of a case, for the test copy.
    """

    def __init__(self, prepared=(), file=None):
        self.prepared, self.file = dict(prepared), Path(file) if file else None
        self.taken = {}  # {client ID: [the cases]}
        self.passes = {}  # {client ID: the last pass number}
        if self.file and self.file.exists():
            kept = json.loads(files.read_text(self.file, files.OF_THE_AML_AGENT))
            self.prepared, self.passes = kept["prepared"] | self.prepared, kept.get("passes", {})

    def prepare(self, client_id, answers):
        self.prepared[client_id] = answers
        self._save()

    def take(self, case):
        client_id = case["client_id"]
        self.taken.setdefault(client_id, []).append(case)
        self.passes[client_id] = case["pass_number"]
        self._save()

    def answer(self, client_id):
        if client_id not in self.passes:
            raise NoCase(client_id)
        number, answers = self.passes[client_id], self.prepared.get(client_id) or [{"answer": CHECKING}]
        return read_answer({"pass_number": number} | answers[min(number, len(answers)) - 1])

    def _save(self):
        if self.file:
            files.make_folder(self.file.parent, files.OF_THE_AML_AGENT)
            files.save(self.file, json.dumps({"prepared": self.prepared, "passes": self.passes}), files.OF_THE_AML_AGENT)


class SaysYes(StandIn):
    """For this copy, which runs without the AML part: every case gets "Approved", so that a new client can go on to an open account. It checks nothing."""

    def answer(self, client_id):
        given = super().answer(client_id)
        return Answer(APPROVED, given.pass_number, approval_number="PRACTICE") if client_id not in self.prepared else given
