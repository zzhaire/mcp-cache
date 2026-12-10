"""Audit totals must not conflate revocation, unknown audits, or oracle answers."""
import unittest
from exp_core.lab.evaluation import delivery_counts, summarize, script_budget, execution_counts


class Counts(unittest.TestCase):
    def test_long_script_budget_and_exhaustion_are_not_success(self):
        task = {"gold": [{"steps": [None] * 140}, {"steps": [None]}]}
        self.assertGreaterEqual(script_budget(task), 421)
        execution = execution_counts({"status": "completed", "budget_exhausted": True})
        self.assertFalse(execution["ok"])
        self.assertEqual(execution["error"], "script_step_budget_exhausted")

    def test_unmeasured_is_not_zero(self):
        row = {"ok": True, **delivery_counts({})}
        total = summarize([row])
        self.assertEqual(total["audit_unknown_runs"], 1)
        self.assertIsNone(total["stale_values"])
        self.assertIsNone(total["wrong_answers"])

    def test_stale_and_revoked_are_distinct_with_repeated_deliveries(self):
        row = {"ok": True, "answer_accuracy_measured": True, "answers": 3, "answers_ok": 2,
               **delivery_counts({"delivery": {"stale": [{"kind": "stale"}, {"kind": "stale"},
                                                         {"kind": "after_revocation"}],
                                               "after_revocation": 1, "check_failed": 1,
                                               "delivered_reads": 4, "references": 2}})}
        total = summarize([row, {"ok": False}])
        self.assertEqual(total["stale_values"], 2)
        self.assertEqual(total["stale_values_cases"], 1)
        self.assertEqual(total["after_revocation"], 1)
        self.assertEqual(total["audited_deliveries"], 6)
        self.assertEqual(total["wrong_answers"], 1)
        self.assertEqual(total["execution_failed"], 1)
        self.assertEqual(total["audit_unknown_runs"], 1)

    def test_simulator_oracle_answers_are_not_measured_accuracy(self):
        total = summarize([{"ok": True, "answer_accuracy_measured": False,
                            "answers": 10, "answers_ok": 10}])
        self.assertEqual(total["answer_measured_runs"], 0)
        self.assertIsNone(total["wrong_answers"])
