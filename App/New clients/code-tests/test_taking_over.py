"""Each new client becomes one application."""
from unittest import mock

from helpers import AppTest, unittest

from app import steps


class TakingOver(AppTest):
    """Reading the form has its own tests."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(steps, "read_the_form"))

    def applications(self):
        return self.parts.database.rows("applications")

    def test_rowan_ackerley_is_taken_over_without_a_form(self):
        steps.run_once(self.parts)
        found = self.applications()
        self.assertEqual([(a["application_id"], a["client_id"], a["received_on"]) for a in found], [("AP-0001", "FW1016", "2026-12-10")])
        self.assertIn(found[0]["stage"], ("New", "Waiting for the client"))

    def test_a_new_client_in_the_crm_gets_the_next_number(self):
        steps.run_once(self.parts)
        self.add_practice_client(1)
        steps.run_once(self.parts)
        self.assertEqual([(a["application_id"], a["client_id"]) for a in self.applications()], [("AP-0001", "FW1016"), ("AP-0002", "FW3001")])

    def test_one_client_never_gets_two_applications(self):
        for _ in range(3):
            steps.run_once(self.parts)
            self.start()  # the app was closed and started again
        self.assertEqual(len(self.applications()), 1)

    def test_a_scan_that_nobody_confirmed_waits(self):
        client_id = self.add_practice_client(2)
        steps.run_once(self.parts)
        self.assertNotIn(client_id, [a["client_id"] for a in self.applications()])
        self.parts.crm.change(client_id, confirmed=True)
        steps.run_once(self.parts)
        self.assertIn(client_id, [a["client_id"] for a in self.applications()])

    def test_all_26_practice_clients_are_taken_over_in_one_round(self):
        for number in range(1, 27):
            self.add_practice_client(number, confirmed=True)
        steps.run_once(self.parts)
        self.assertEqual(len(self.applications()), 27)

    def test_no_second_copy_of_the_client_is_kept(self):
        """A message in the outbox holds the name, as each letter does. Nothing else does."""
        steps.run_once(self.parts)
        for part in self.parts.database.fields.parts:
            if part != "messages":
                self.assertNotIn("Rowan", str(self.parts.database.rows(part)), part)


if __name__ == "__main__":
    unittest.main()
