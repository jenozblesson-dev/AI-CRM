"""Makes a folder in the form of the final sets from practice data (section 10, "The final test of version 1", points 7 and 9). It is for the rehearsal and for the code tests, and it is no result.

    python code-tests/make_final_form.py <new folder>
"""
import shutil
import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import final_form, testruns  # noqa: E402

CHOSEN = {"Questions": [f"Q{n:02}" for n in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 16, 25, 27)],
          "Papers": ["P01", "P06", "P18", "P26", "P30", "P05", "P14", "P22", "P08", "P29"],  # 5 PDFs with text, 3 scans and 2 phone photos
          "Notes": ["N01", "N02", "N03", "N07", "N08", "N16", "N04", "N05", "N06", "N20"]}  # 6 notes and 4 emails
REHEARSAL = "Rehearsal with practice data. This is no result."


def make(folder):
    folder = Path(folder)
    (folder / final_form.FOLDER).mkdir(parents=True)
    book, numbers = openpyxl.Workbook(), {}
    book.active.title = "About"
    book.active.append([REHEARSAL])
    for name, columns in final_form.COLUMNS.items():
        sheet = book.create_sheet(name)
        sheet.append(columns)
        practice = testruns._sheet(name)
        if name == "Paper details":
            for row in practice:
                if row["Paper"] in numbers:
                    sheet.append([numbers[row["Paper"]], *(row[column] for column in columns[1:])])
            continue
        for n, number in enumerate(CHOSEN[name], 1):
            row = dict(next(one for one in practice if one["No."] == number))
            row["No."] = numbers[number] = f"{final_form.NUMBERS[name][0]}{n:02}"
            if name == "Papers":
                old = Path(row["File"])
                row["File"] = f"{row['No.']}{old.suffix}"
                shutil.copy(testruns.ANSWERS.parent / "papers" / old, folder / final_form.FOLDER / row["File"])
            if name == "Notes" and row["What should happen"] != final_form.NOTHING_SAVED or name == "Papers" and row["Kind"] != final_form.PDF and row["What should happen"] == final_form.SAVED:
                row["What should happen"] = final_form.CONFIRMS  # the smaller form of version 1
            sheet.append([row[column] for column in columns])
    book.save(folder / final_form.FILE)
    return folder


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).exists():
        sys.exit("Give the name of a new folder.")
    print(f"Made from practice data: {make(sys.argv[1])}")
