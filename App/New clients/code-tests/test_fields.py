"""Everything that is stored can be asked, and nothing else can be stored."""
import json

from helpers import PROJECT, AppTest, unittest

from app import access, fields


class Fields(AppTest):
    def setUp(self):
        super().setUp()
        self.listed = fields.load()

    def test_each_field_has_a_group_of_section_5_and_its_own_question(self):
        questions = []
        for part in self.listed.parts.values():
            for field in part.fields.values():
                self.assertIn(field.group, set("KLMNOP") | {"AJ"}, field.name)
                self.assertIn(field.kind, fields.KINDS)
                self.assertEqual(field.kind == "choice", bool(field.choices), field.name)
                questions.append(field.question)
        self.assertEqual(len(questions), len(set(questions)))

    def test_the_parts_have_other_names_than_in_the_crm(self):
        """Both lists are used by one Ask box later. Only the two lists about the work of the AI are the same."""
        crm = json.loads((PROJECT.parent / "Programs" / "fields.json").read_text(encoding="utf-8"))
        ours, theirs = {part: set(p.fields) for part, p in self.listed.parts.items()}, {p["key"]: {f["key"] for f in p["fields"]} for p in crm["parts"]}
        self.assertEqual(set(ours) & set(theirs), {"ai_saves", "suggestions"})
        self.assertEqual(ours["ai_saves"], theirs["ai_saves"])
        self.assertEqual(ours["suggestions"] - theirs["suggestions"], {"application_id", "opened_at", "value_group"})
        self.assertLessEqual(theirs["suggestions"], ours["suggestions"])

    def test_only_the_national_insurance_number_and_its_readings_are_in_group_m(self):
        self.assertEqual([f.key for p in self.listed.parts.values() for f in p.fields.values() if f.group == "M"], ["ni_number", "ni_by_model", "ni_by_second"])

    def test_what_shows_that_the_aml_team_asked_has_a_group_of_its_own(self):
        """PAP-09. One access check covers each page, the Ask box and a spreadsheet."""
        self.assertEqual([f"{p.key}.{f.key}" for p in self.listed.parts.values() for f in p.fields.values() if f.group == "AJ"],
                         ["needed_papers.ask_on_portal", "needed_papers.asked_by", "hand_overs.application_id", "hand_overs.handed_on", "hand_overs.handed_papers", "hand_overs.handed_data", "aml_answers.application_id", "aml_answers.aml_answer", "aml_answers.answered_on", "aml_answers.approval_number",
                          "account_openings.application_id", "account_openings.opening", "account_openings.opening_asked_on", "account_openings.opening_state"])
        self.assertEqual({job for job, may in access.JOBS.items() if "AJ" in may.groups},
                         {"New Business adviser", "Head of New Business", "AML Analyst", "Senior AML Analyst and deputy MLRO", "Money Laundering Reporting Officer (MLRO)"})

    def test_a_detail_that_is_not_in_the_list_cannot_be_stored(self):
        with self.assertRaises(fields.UnknownField):
            self.parts.database.add("form_details", application_id="AP-0001", passport_number="123")


if __name__ == "__main__":
    unittest.main()
