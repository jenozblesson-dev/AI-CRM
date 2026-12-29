"""The check of the form of the final sets (section 10, version 1.49, point 8). The sets here are made from the practice sets. The real ones are never opened by a test."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl
from helpers import PROJECT
from make_final_form import make

from app import accounts, final_form, testruns, texts
from app.final_form import COLUMNS, Form

_made = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)


def setUpModule():
    make(Path(_made.name) / "good")


class FinalFormTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        shutil.copytree(Path(_made.name) / "good", self.folder, dirs_exist_ok=True)

    def change(self, sheet, row, column, value):
        book = openpyxl.load_workbook(self.folder / final_form.FILE)
        book[sheet].cell(row, COLUMNS[sheet].index(column) + 1).value = value
        book.save(self.folder / final_form.FILE)

    def row_of(self, sheet, **where):
        book = openpyxl.load_workbook(self.folder / final_form.FILE, read_only=True, data_only=True)
        rows = list(book[sheet].iter_rows(values_only=True))
        book.close()
        return next(n for n, row in enumerate(rows, 1) if n > 1 and all(dict(zip(rows[0], row))[column] == value for column, value in where.items()))

    def test_a_good_folder_fits_and_is_counted(self):
        form = Form(self.folder)
        self.assertEqual(form.problems, [])
        self.assertEqual({name: form.counts[name] for name in ("Questions", "Papers", "Notes", "Files of papers")}, {"Questions": 15, "Papers": 10, "Notes": 10, "Files of papers": 10})

    def test_each_wrong_cell_is_named_by_its_place_and_never_by_its_words(self):
        secret = "Zebedee Quux"
        for sheet, column, number in (("Questions", "Asked by", "FQ03"), ("Questions", "Source", "FQ01"), ("Questions", "Right records", "FQ02"), ("Questions", "Right number", "FQ04"), ("Papers", "Kind", "FP02"), ("Papers", "How it looks", "FP03"),
                                      ("Papers", "Type of paper", "FP01"), ("Papers", "Client", "FP01"), ("Papers", "What should happen", "FP05"), ("Papers", "File", "FP06"), ("Notes", "Kind", "FN01"), ("Notes", "Reason", "FN02"),
                                      ("Notes", "Signs", "FN03"), ("Notes", "Tasks", "FN04"), ("Notes", "What should happen", "FN05"), ("Notes", "Direction", "FN06")):
            with self.subTest(column=column):
                n = self.row_of(sheet, **{"No.": number})
                book = openpyxl.load_workbook(self.folder / final_form.FILE)
                before = book[sheet].cell(n, COLUMNS[sheet].index(column) + 1).value
                self.change(sheet, n, column, secret)
                said = "\n".join(Form(self.folder).problems)
                self.assertIn(f'sheet "{sheet}", column "{column}", number {number}', said)
                self.assertNotIn("Zebedee", said)
                self.change(sheet, n, column, before)
        self.assertEqual(Form(self.folder).problems, [])

    def test_an_answer_that_is_no_known_message_is_found_only_without_records_and_number(self):
        n = self.row_of("Questions", **{"Right answer in words": final_form.MESSAGES[0]})
        self.change("Questions", n, "Right answer in words", "I can't find this.")
        self.assertEqual(len(Form(self.folder).problems), 1)

    def test_rows_numbers_columns_and_sheets_are_counted(self):
        self.change("Notes", 3, "No.", "FN01")
        said = "\n".join(Form(self.folder).problems)
        self.assertIn("the number FN02 is missing", said)
        self.assertIn("the number FN01 stands there more than once", said)
        self.change("Notes", 3, "No.", "N99")
        said = "\n".join(Form(self.folder).problems)
        self.assertIn('column "No.", row 3: is none of FN01 to FN10', said)
        self.assertNotIn("N99", said)
        self.change("Notes", 1, "Signs", "Sign")
        self.assertIn('the column "Signs" is missing', "\n".join(Form(self.folder).problems))
        book = openpyxl.load_workbook(self.folder / final_form.FILE)
        del book["Papers"]
        book.save(self.folder / final_form.FILE)
        self.assertIn(f'{final_form.FILE}: the sheet "Papers" is missing.', Form(self.folder).problems)

    def test_the_files_of_the_papers_fit_their_rows(self):
        papers = sorted((self.folder / "papers").iterdir())
        papers[0].rename(papers[0].with_name("Zebedee.pdf"))
        said = "\n".join(Form(self.folder).problems)
        self.assertIn('names a file that is not in the folder "papers"', said)
        self.assertIn("1 file that no row names", said)
        self.assertNotIn("Zebedee", said)
        (self.folder / "papers" / "Zebedee.pdf").rename(papers[0])
        n = self.row_of("Papers", Kind="Phone photo")
        self.assertEqual(Form(self.folder).problems, [])
        photo = self.folder / "papers" / openpyxl.load_workbook(self.folder / final_form.FILE)["Papers"].cell(n, 2).value
        photo.write_bytes(b"no picture")
        self.assertIn("whose content is not what its ending says", "\n".join(Form(self.folder).problems))

    def test_a_scan_that_holds_text_is_found(self):
        book = openpyxl.load_workbook(self.folder / final_form.FILE)
        files = {row[2]: row[1] for row in book["Papers"].iter_rows(min_row=2, values_only=True) if row[1].endswith(".pdf")}
        shutil.copy(self.folder / "papers" / files["PDF with text"], self.folder / "papers" / files["Scan"])
        self.assertIn("names a PDF with text, and the kind is a scan or photo", "\n".join(Form(self.folder).problems))

    def test_it_runs_by_itself_in_another_folder(self):
        """It is copied to where the sets are kept, so it may not need any other file of the CRM."""
        alone = self.folder / "alone"
        alone.mkdir()
        shutil.copy(PROJECT / "app" / "final_form.py", alone)
        for good in (True, False):
            done = subprocess.run([sys.executable, "-W", "ignore", "final_form.py", str(self.folder)], cwd=alone, capture_output=True, text=True)
            self.assertEqual((done.returncode, "The form fits." in done.stdout, done.stderr), (0 if good else 1, good, ""), done.stdout)
            (self.folder / final_form.FILE).write_bytes(b"no Excel file")

    def test_the_wordings_are_those_of_the_practice_file_and_of_the_crm(self):
        from app import fields
        from app.main import STAFF
        listed = fields.load()
        for sheet, column, known in (("Papers", "Kind", final_form.KINDS["Papers"]), ("Papers", "How it looks", final_form.LOOKS), ("Papers", "Type of paper", final_form.TYPES), ("Papers", "What should happen", (final_form.SAVED, final_form.WAITS, final_form.CONFIRMS)),
                                     ("Paper details", "Detail", final_form.DETAILS), ("Notes", "Kind", final_form.KINDS["Notes"]), ("Notes", "Reason", final_form.REASONS), ("Notes", "Signs", final_form.SIGNS)):
            self.assertLessEqual({row[column] for row in testruns._sheet(sheet)} - {None}, set(known), column)
        for sheet, columns in COLUMNS.items():
            self.assertEqual(list(testruns._sheet(sheet)[0]), columns)
        self.assertEqual(set(final_form.REASONS), set(listed.parts["contacts"].fields["reason"].choices))
        self.assertEqual(set(final_form.TYPES) - {"Something else"}, set(listed.parts["papers"].fields["type"].choices))
        self.assertEqual({*final_form.STAFF, "leaver"}, {row[0] for row in accounts.staff_list(STAFF)})
        self.assertEqual(set(final_form.MESSAGES), {re.sub(r"\d+", "#", texts.say(name)) for name in ("nothing_found", "no_record_fits", "which_client", "aml_not_shown", "hold_reason_not_shown", "no_client_access", "one_client")})


if __name__ == "__main__":
    unittest.main()
