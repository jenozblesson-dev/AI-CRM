"""The stand-in for the CRM's link: what the tool gets about a new client, before the CRM has a link of its own."""
import json

from helpers import PROJECT, AppTest, crm, unittest


class StandInForTheCrm(AppTest):
    def test_starts_with_the_one_client_who_is_not_open_yet(self):
        self.assertEqual(self.parts.crm.new_clients(), ["FW1016"])

    def test_gives_the_client_with_people_and_contact_details(self):
        rowan = self.parts.crm.client("FW1016")
        self.assertEqual((rowan["client"]["client_name"], rowan["client"]["product"], rowan["client"]["email"]), ("Rowan Ackerley", "Investment Account", "rowan.ackerley@mail.example"))
        self.assertEqual(rowan["people"][0]["date_of_birth"], "1988-12-12")
        self.assertEqual(rowan["papers"], [])

    def test_words_that_say_nothing_was_given_count_as_empty(self):
        rowan = self.parts.crm.client("FW1016")["client"]
        self.assertIsNone(rowan["amount"])
        self.assertIsNone(rowan["source_of_wealth"])

    def test_holds_no_aml_information(self):
        for file in self.folder.rglob("*"):
            if file.is_file():
                self.assertNotIn(b"Application is not finished", file.read_bytes())
        self.assertFalse({"last_rating", "last_review", "staff_note"} & set(self.parts.crm.client("FW1016")["client"]))

    def test_uses_only_fields_that_the_crm_has(self):
        listed = json.loads((PROJECT.parent / "Programs" / "fields.json").read_text(encoding="utf-8"))
        fields = {part["key"]: {f["key"] for f in part["fields"]} for part in listed["parts"]}
        self.add_practice_client(5)
        for client_id in ("FW1016", "FW3005"):
            record = self.parts.crm.client(client_id)
            self.assertLessEqual(set(record["client"]), fields["clients"])
            for who in record["people"]:
                self.assertLessEqual(set(who), fields["people"])
            for paper in record["papers"]:
                self.assertLessEqual(set(paper) - {"read", "original_by_post"}, fields["papers"])  # both come with the CRM's next version: the values on the paper, and MSG-16

    def test_a_client_who_is_not_confirmed_is_not_given_out(self):
        client_id = self.add_practice_client(2)
        self.assertNotIn(client_id, self.parts.crm.new_clients())
        self.parts.crm.change(client_id, confirmed=True)
        self.assertIn(client_id, self.parts.crm.new_clients())

    def test_the_file_of_a_paper_can_be_read(self):
        client_id = self.add_practice_client(1)
        paper = self.parts.crm.client(client_id)["papers"][0]
        self.assertTrue(self.parts.crm.file_of(client_id, paper["paper_id"]).read_bytes().startswith(b"%PDF"))

    def test_keeps_its_data_after_the_app_was_closed(self):
        client_id = self.add_practice_client(1)
        self.start()
        self.assertEqual(self.parts.crm.new_clients(), ["FW1016", client_id])

    def test_an_unknown_client_is_refused(self):
        with self.assertRaises(crm.UnknownClient):
            self.parts.crm.client("FW9999")


if __name__ == "__main__":
    unittest.main()
