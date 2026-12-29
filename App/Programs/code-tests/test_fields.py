"""The list of fields: everything that the CRM may store, with the group of information it belongs to."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from app import database, fields  # noqa: E402


class FieldsTest(unittest.TestCase):
    def setUp(self):
        self.fields = fields.load()

    def test_every_field_has_a_name_other_words_a_group_and_a_test_question(self):
        for part in self.fields.parts.values():
            for field in part.fields.values():
                with self.subTest(part=part.key, field=field.key):
                    self.assertTrue(field.name)
                    self.assertIsInstance(field.words, tuple)
                    self.assertIn(field.group, "ABCDEF")
                    self.assertTrue(field.question.strip())
                    self.assertIn(field.kind, fields.KINDS)

    def test_no_field_belongs_to_the_aml_group(self):
        groups = {field.group for part in self.fields.parts.values() for field in part.fields.values()}
        self.assertEqual(groups, set("ABCDEF"))

    def test_groups_follow_section_5(self):
        group = lambda part, field: self.fields.parts[part].fields[field].group  # noqa: E731
        self.assertEqual(group("clients", "client_name"), "A")
        self.assertEqual(group("clients", "email"), "A")
        self.assertEqual(group("clients", "amount"), "D")
        self.assertEqual(group("clients", "source_of_wealth"), "F")
        self.assertEqual(group("contacts", "what_was_said"), "B")
        self.assertEqual(group("tasks", "due"), "B")
        self.assertEqual(group("support_notes", "support"), "C")
        self.assertEqual(group("permissions", "person"), "C")
        self.assertEqual(group("withdrawals", "status"), "D")
        self.assertEqual(group("address_changes", "new_address"), "A")

    def test_a_paper_about_the_money_is_in_group_f_and_others_in_e(self):
        self.assertEqual(self.fields.paper_group("Source of wealth evidence"), "F")
        self.assertEqual(self.fields.paper_group("Application form"), "F")
        self.assertEqual(self.fields.paper_group("Passport"), "E")

    def test_a_paper_of_a_type_that_is_not_known_gets_the_stricter_group(self):
        self.assertEqual(self.fields.paper_group("Something new"), "F")

    def test_no_two_fields_of_one_part_share_a_name(self):
        for part in self.fields.parts.values():
            names = [field.name for field in part.fields.values()]
            self.assertEqual(len(names), len(set(names)), part.key)

    def test_a_field_without_a_group_is_refused(self):
        listed = json.loads(fields.FILE.read_text(encoding="utf-8"))
        del listed["parts"][0]["fields"][0]["group"]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            file = Path(folder) / "fields.json"
            file.write_text(json.dumps(listed), encoding="utf-8")
            with self.assertRaises(TypeError):
                fields.load(file)


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.data = database.Database(Path(folder.name) / "crm.sqlite", fields.load())

    def test_a_record_is_kept_and_an_empty_detail_stays_empty(self):
        self.data.add("clients", client_id="FW3001", client_name="Test Client")
        found = self.data.rows("clients")
        self.assertEqual([row["client_name"] for row in found], ["Test Client"])
        self.assertIsNone(found[0]["amount"])

    def test_a_field_that_is_not_in_the_list_cannot_be_stored(self):
        with self.assertRaises(fields.UnknownField):
            self.data.add("clients", client_id="FW3001", last_rating="High")
        self.assertEqual(self.data.rows("clients"), [])

    def test_a_field_added_to_the_list_can_be_stored_without_other_changes(self):
        listed = json.loads(fields.FILE.read_text(encoding="utf-8"))
        listed["parts"][0]["fields"].append({"key": "language", "name": "Language", "words": [], "kind": "text", "group": "A", "question": "Who speaks Welsh?"})
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            file = Path(folder) / "fields.json"
            file.write_text(json.dumps(listed), encoding="utf-8")
            data = database.Database(Path(folder) / "crm.sqlite", fields.load(file))
            data.add("clients", client_id="FW3001", language="Welsh")
            self.assertEqual(data.rows("clients")[0]["language"], "Welsh")


if __name__ == "__main__":
    unittest.main()
