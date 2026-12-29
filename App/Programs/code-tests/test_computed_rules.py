"""Facts that are worked out with a rule: is something late? The right results come from the rule itself, so a new value does not break these tests."""
import unittest
from datetime import date

from helpers import AppTest

from app import computed, rules


class ComputedRulesTest(AppTest):
    def rows(self, part):
        return [computed.add(part, row) for row in self.parts.database.rows(part)]

    def used(self, start, end):
        return rules.working_days_used(date.fromisoformat(start), date.fromisoformat(end) if end else rules.TODAY)

    def check(self, row, start, end, allowed):
        self.assertEqual((row["days_allowed"], row["late"]), (allowed, "Yes" if self.used(start, end) > allowed else "No"), row)

    def test_address_changes(self):
        for row in self.rows("address_changes"):
            self.check(row, row["date_asked"], row["date_changed"], rules.value("days_address_change", row["date_asked"]))

    def test_transfers(self):
        for row in self.rows("transfers"):
            self.check(row, row["papers_received"], row["date_finished"], rules.value("days_transfer", row["papers_received"]))

    def test_ordinary_withdrawals(self):
        for row in self.rows("withdrawals"):
            if row["status"] != "On hold" and row["same_day"] != "Yes" and "New bank account" not in (row["note"] or ""):
                self.check(row, row["date_asked"], row["date_paid"], rules.value(computed.DAYS_FOR[row["product"]], row["date_asked"]))


if __name__ == "__main__":
    unittest.main()
