"""The second reading tool. It knows where each box is on the company's form, and reads the boxes without the AI model."""
import json

import openpyxl
from helpers import PROJECT, unittest
from pypdf import PdfReader

from app import fields, form

ANSWERS = PROJECT / "tests" / "practice-answers.xlsx"
CRM_PAPERS = PROJECT.parent / "Programs" / "tests" / "papers"
KEYS = {f.name: f.key for f in fields.load().parts["form_details"].fields.values()}


def right_answers():
    """{PA-01: {field: value}}, from the answers file. Only tests read it."""
    book = openpyxl.load_workbook(ANSWERS, read_only=True)
    found = {}
    for no, name, value in book["Form"].iter_rows(min_row=2, values_only=True):
        found.setdefault(no, {})[KEYS[name]] = value
    book.close()
    return found


def form_of(no):
    return next((PROJECT / "tests" / "applications" / no).glob("01 *"))


class TypedForms(unittest.TestCase):
    def test_reads_every_field_of_the_25_typed_practice_forms(self):
        records, right = json.loads((PROJECT / "tests" / "practice-crm.json").read_text(encoding="utf-8")), right_answers()
        for no in sorted(set(right) - {"PA-02"}):
            with self.subTest(no):
                paper = form.open_form(form_of(no))
                self.assertFalse(paper.is_picture)
                self.assertEqual(form.needed_parts(form.read_boxes(paper), records[no]["client"]), right[no])

    def test_a_file_that_is_not_the_form_is_refused(self):
        with self.assertRaises(form.NotTheForm):
            form.open_form(PROJECT / "tests" / "applications" / "PA-05" / "03 List of directors.pdf")

    def test_the_places_of_the_printed_words_fit_the_form(self):
        """Fails when Shared/application-form.pdf changes. Then run tests/making/make_form_words.py again."""
        reader = PdfReader(form.EMPTY_FORM)
        for name, page in ((form.FIRST, reader.pages[0]), (form.LAST, reader.pages[-1])):
            printed = " ".join(page.extract_text().split())
            starts = [(x, y) for _, x, y in form.empty_form()[name].texts]
            for line in form._printed_words()[name]:
                words, (_, left, low, _) = " ".join(word[0] for word in line), line[0]
                self.assertIn(words, printed)
                self.assertTrue(any(abs(x - left) < 3 and -1 < y - low < 6 for x, y in starts), words)

    def test_an_amount_is_a_number_only_when_it_is_written_as_one(self):
        for words, right in (("5,000", 5000), ("£5,000", 5000), ("5000 pounds", 5000), ("5,000.00", 5000), ("about 5,000", None), ("5,00", None), ("", None)):
            self.assertEqual(form.amount(words), right, words)

    def test_two_ticked_boxes_count_as_no_answer(self):
        self.assertIsNone(form.one_of({"Steady": True, "Balanced": True, "Growth": False}))


class ScannedForms(unittest.TestCase):
    """With the real second reading tool."""

    def test_reads_every_field_of_the_scanned_practice_form(self):
        paper = form.open_form(form_of("PA-02"))
        self.assertTrue(paper.is_picture)
        self.assertTrue(paper.picture_of("first_amount").startswith(b"\x89PNG"))
        self.assertEqual(form.needed_parts(form.read_boxes(paper), {"product": "Personal Pension", "client_type": "Individual"}), right_answers()["PA-02"])

    def test_a_photo_taken_from_an_angle(self):
        read = form.read_boxes(form.open_form(CRM_PAPERS / "P04.pdf"))
        self.assertEqual((read["first_kind"], read["first_amount"], read["option"], read["letters_to"]), ("Single payment", 150000, "Balanced", "My home address"))
        self.assertEqual(read["signatures"], [{"name": "Marek Dunmorrow", "signed_on": "2026-12-18"}, {"name": "Olivia Dunmorrow", "signed_on": "2026-12-18"}])

    def test_a_form_that_was_filled_in_by_hand(self):
        read = form.read_boxes(form.open_form(CRM_PAPERS / "P08.pdf"))
        self.assertEqual((read["first_kind"], read["first_amount"], read["option"]), ("Single payment", 15000, "Growth"))
        self.assertEqual((read["signatures"], read["unclear"]), ([{"name": "Rufus Kettleby", "signed_on": "2026-12-27"}], {}))


if __name__ == "__main__":
    unittest.main()
