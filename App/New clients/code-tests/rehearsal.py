"""A rehearsal of the whole one-time test, with 10 practice applications and 10 practice replies in the shape of the one-time set. It is not a score.

    python code-tests/rehearsal.py            with the AI model of the tool. Only when no other tool uses it
    python code-tests/rehearsal.py --pretend  with a pretend model that reads every form without a mistake

It uses the same program as the one-time test, with files and a folder for its results of its own (app-data/rehearsals). It never opens tests/final,
and the one real run stays unused.
"""
import io
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import openpyxl

PROJECT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(PROJECT), str(PROJECT / "code-tests")]

from pretend_model import PretendModel  # noqa: E402

from app import files, main, reportpdf, sets, testruns  # noqa: E402

APPLICATIONS = ["PA-01", "PA-02", "PA-04", "PA-09", "PA-10", "PA-11", "PA-12", "PA-13", "PA-14", "PA-23"]
REPLIES = ["R01", "R02", "R03", "R04", "R05", "R06", "R12", "R13", "R14", "R19"]


def final_shape(folder):
    """The files of a one-time set, cut out of the practice set."""
    wanted, practice = set(APPLICATIONS + REPLIES), PROJECT / "tests"
    for no in APPLICATIONS:
        files.copy_folder(practice / "applications" / no, folder / "applications" / no, files.OF_THE_SET)
    files.make_folder(folder / "replies", files.OF_THE_SET)
    for no in REPLIES:
        files.copy(practice / "replies" / f"{no}.eml", folder / "replies" / f"{no}.eml", files.OF_THE_SET)
    book = openpyxl.load_workbook(practice / "practice-answers.xlsx")
    for page in book:
        if page.title != "Read me":
            rows = [row for row in page.iter_rows(min_row=2, values_only=True) if row[0] in wanted]
            page.delete_rows(2, page.max_row)
            for row in rows:
                page.append(row)
    kept = io.BytesIO()
    book.save(kept)
    files.save(folder / "answers.xlsx", kept.getvalue(), files.OF_THE_SET)
    records = json.loads((practice / "practice-crm.json").read_text(encoding="utf-8"))
    files.save(folder / "crm.json", json.dumps({no: one for no, one in records.items() if no in wanted}), files.OF_THE_SET)
    files.copy(sets.PRACTICE.registers, folder / "registers.xlsx", files.OF_THE_SET)
    return sets.replace(sets.FINAL, folder=folder, registers=folder / "registers.xlsx")


class AllRight:
    """Reads each form without a mistake, prepares nothing, and stops after some forms when a test wants that."""

    def __init__(self, runs, place, stops_after=None):
        self.runs, self.stops_after = runs, stops_after
        self.models = [PretendModel(one["right"]) for one in sets.practice_forms(place)]

    def __call__(self, messages, schema):
        done = len(self.runs.final_run()["marks"])
        if done == self.stops_after:
            raise testruns.model.ModelStopped
        if done < len(self.models):
            return self.models[done](messages, schema)
        return json.dumps({"changes": []} if "changes" in schema["required"] else {"section": None, "line": "", "answer": None})


def rehearse(results, pretend, run_checks=None):
    """Gives (what stands on the screen, the report as a PDF)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        runs = testruns.TestRuns(results / f"{datetime.now():%Y-%m-%d %H-%M-%S}", make=main.everything)
        runs.rehearsal, runs.final_set, runs.run_checks = True, final_shape(Path(place)), run_checks or runs.run_checks
        if pretend:
            runs.ask = AllRight(runs, runs.final_set)
        screen = testruns.command([testruns.FINAL], runs)
        report = runs.folder / "report.pdf"
        files.save(report, reportpdf.pdf(runs.final_run()), files.RESULTS)
        return screen, report


if __name__ == "__main__":
    print(*rehearse(PROJECT / "app-data" / "rehearsals", "--pretend" in sys.argv), sep="\n")
