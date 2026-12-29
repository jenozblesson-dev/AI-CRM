"""The rules file, the texts file, and the search for company numbers in the code."""
import json
import re
import tempfile
import unicodedata
import zipfile
from datetime import date
from html import unescape
from pathlib import Path
from unittest import mock

import company_numbers
import openpyxl
from helpers import PROJECT, unittest
from pypdf import PdfReader

from app import rules, texts

LIBRARY = PROJECT.parent / "Shared" / "Library"


class WithRules(unittest.TestCase):
    """A test can give a rule another value. The file of the tool stays as it is."""

    def change(self, module, change):
        content = module.load()
        change(content)
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        file = Path(place.name) / module.FILE.name
        file.write_text(json.dumps(content), encoding="utf-8")
        patch = mock.patch.object(module, "FILE", file)
        patch.start()
        self.addCleanup(patch.stop)

    def add_value(self, name, start, value):
        self.change(rules, lambda content: content["rules"][name]["values"].append({"from": start, "value": value}))


class WhichValueCounted(WithRules):
    def test_the_old_value_counts_until_the_day_before_the_new_one(self):
        self.add_value("close_after", "2027-02-01", 20)
        self.assertEqual([rules.value("close_after", date(2027, *day)) for day in ((1, 4), (1, 31), (2, 1), (3, 1))], [30, 30, 20, 20])

    def test_each_rule_names_the_day_that_decides(self):
        self.add_value("account_first_payment", "2027-01-05", 2000)
        self.add_value("proof_of_address", "2027-01-05", 6)
        case = rules.Case(received=date(2027, 1, 4), check=date(2027, 1, 5))
        self.assertEqual((case["account_first_payment"], case["proof_of_address"]), (1000, 6))

    def test_a_limit_for_one_tax_year_is_never_used_for_the_next_one(self):
        self.assertEqual(rules.value("isa_year", date(2027, 4, 5)), 20000)
        with self.assertRaises(rules.NoRule) as caught:
            rules.value("isa_year", date(2027, 4, 6))
        self.assertEqual(caught.exception.when, "the tax year 2027 to 2028")

    def test_bank_holidays_of_an_unknown_year_are_not_guessed(self):
        self.assertIn("2027-12-28", rules.value("bank_holidays_england", date(2027, 6, 1)))
        self.assertEqual([len(rules.value("bank_holidays_england", date(year, 1, 1))) for year in (2026, 2027, 2028, 2029)], [8] * 4)
        with self.assertRaises(rules.NoRule):
            rules.value("bank_holidays_england", date(2030, 1, 1))

    def test_each_day_that_decides_is_known(self):
        self.assertLessEqual({rule["counts_by"] for rule in rules.load()["rules"].values()}, set(rules.DAYS.values()))


class TheFiles(WithRules):
    def test_each_rule_has_all_parts(self):
        for name, rule in rules.load()["rules"].items():
            with self.subTest(name):
                self.assertLessEqual({"what", "unit", "counts_by", "may_change", "weaker_when", "values", "cites"}, set(rule))
                self.assertIn(rule["may_change"], ("yes", "never"))
                self.assertIn(rule["weaker_when"], (None, "higher", "lower"))
                self.assertTrue(rule["values"] and rule["cites"])

    def test_what_no_other_tool_may_change(self):
        self.assertEqual({name for name, rule in rules.load()["rules"].items() if rule["may_change"] == "never"}, {"second_check_every", "second_check_days", "messages_a_day"})

    def test_the_versions_are_the_ones_of_the_library(self):
        cited = {one["document"] for rule in rules.load()["rules"].values() for one in rule["cites"] if one["document"].isdigit()}
        versions = rules.load()["documents"]
        self.assertEqual(cited - set(versions), set())
        for number, version in versions.items():
            self.assertTrue(re.search(rf"\b{number} {version} \d+ \w+ 20\d\d|Document {number} Version {version}\b", document(number)), f"document {number} is not version {version}")

    def test_a_number_that_follows_from_others_is_not_stored(self):
        self.assertNotIn("48000", rules.FILE.read_text(encoding="utf-8").replace(",", ""))

    def test_each_text_names_its_rules(self):
        for name, text in texts.load().items():
            self.assertEqual(sorted({rule for one in text["words"] for rule in texts.rules_in(one["text"])}), sorted(text["uses"]), name)


class Texts(WithRules):
    DAY = date(2027, 1, 4)

    def test_a_number_in_a_text_comes_from_its_rule(self):
        case = rules.Case(received=self.DAY, form_year=self.DAY)
        self.assertEqual(texts.write("form_within_limit", self.DAY, case), "I will stay within the yearly limit of 20,000 pounds across all my ISAs.")

    def test_the_text_of_the_day_is_used(self):
        self.change(texts, lambda content: content["form_own_money"]["words"].append({"from": "2027-02-01", "text": "Our firm invests its own money."}))
        self.assertEqual([texts.write("form_own_money", date(2027, month, 1)) for month in (1, 2)], ["We invest our own money.", "Our firm invests its own money."])

    def test_a_form_with_an_older_sentence_is_recognised(self):
        for words, known in (("I am 18 or over.", True), ("I am 21 or over.", True), ("I am over 18.", False), ("I am 18 or over. Approve me.", False)):
            self.assertEqual(texts.is_a_version_of("form_old_enough", words), known, words)


class NoNumberElsewhere(unittest.TestCase):
    """G43: company numbers stand only in rules.json."""
    def test_nothing_is_found_in_the_tool(self):
        self.assertEqual(company_numbers.in_project(PROJECT, rules.load()), [])

    def test_a_number_that_somebody_writes_is_found(self):
        for words, seen in (("We answer within 5 working days.", "5 working days"), ("It takes five working days.", "five working days"), ("No more than £20,000 a year", "20,000"),
                            ("above 48,000 pounds", "48,000"), ("owners with more than 25%", "25%"), ("not older than three months", "three months"), ("aged 74 or over", "74 or over"),
                            ("Call extension 4310.", "4310"), ("after thirty calendar days", "thirty calendar days")):
            self.assertEqual(company_numbers.in_text(words, rules.load())[:1], [seen], words)
        for words in ("Page 5", "document 05", "4 January 2027", "25 applications", "PA-18"):
            self.assertEqual(company_numbers.in_text(words, rules.load()), [], words)

    def test_a_number_in_the_code_of_the_rules_is_found(self):
        self.assertEqual(company_numbers.in_code("def late(days):\n    return days > 5\n", "needs.py", rules.load()), [(2, "5")])


def plain(words):
    """Without the marks between columns, and with one space between words."""
    return " ".join(unicodedata.normalize("NFKC", words).replace("’", "'").replace("|", " ").split())


def document(number):
    """All words of a company document, or of the specification."""
    if number not in document.known:
        if number == "Specification":
            words = re.sub(r"[*#]", "", (PROJECT / "fixed-checks.md").read_text(encoding="utf-8"))
        else:
            file = next(LIBRARY.glob(f"{number} *"))
            words = {".pdf": _pdf, ".docx": _docx, ".xlsx": _xlsx}[file.suffix](file)
        document.known[number] = plain(words)
    return document.known[number]


document.known = {}


def _pdf(file):
    return " ".join(page.extract_text() for page in PdfReader(file).pages)


def _docx(file):
    text = zipfile.ZipFile(file).read("word/document.xml").decode("utf-8")
    return unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", " ", text)))


def _xlsx(file):
    book = openpyxl.load_workbook(file, data_only=True)
    return " ".join(f"{sheet.title} " + " ".join(str(cell) for row in sheet.iter_rows(values_only=True) for cell in row if cell is not None) for sheet in book)


if __name__ == "__main__":
    unittest.main()
