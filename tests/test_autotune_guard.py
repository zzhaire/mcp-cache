"""The guard-rail switch of ours/autotune.py, on a fake simulator."""
import unittest
import json
import tempfile
from pathlib import Path
from unittest import mock

from exp_core.scheduler_policy import resolve
from ours import autotune
from ours.rsi_space import get_value

CASES = ["a", "b"]
GUARD = ["g"]


def fake_measure(case_ids, method, policy, workers):
    # The cheapest candidate (max_items=24) delivers a stale value on the guard
    # case; everything else costs the same as the start.
    risky = policy is not None and get_value(policy, "publish.max_items") == 24
    rows = []
    for task in case_ids:
        cost = 5 if risky else 10
        rows.append({"task": task, "ok": True, "rounds": cost, "requests": cost,
                     "context_bytes": cost, "answers": 1, "answers_ok": 1,
                     "stale": 1 if (risky and task in GUARD) else 0})
    return rows


def run(enforce):
    bare = {t: {m: 10 for m in autotune.METRICS} for t in CASES}
    with mock.patch.object(autotune.sim, "measure_many", fake_measure):
        return autotune.search(resolve("unified"), CASES, bare, 1, lambda _: None,
                               GUARD, {}, enforce)


class GuardSwitch(unittest.TestCase):
    def test_cli_defaults_to_recording_and_saves_dev_guard_and_heldout(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, ids in (("dev", ["a"]), ("held", ["b"]), ("guard", ["g"])):
                (root / (name + ".json")).write_text(json.dumps({"cases": [
                    {"case_id": tid, "scenario": "external_slow"} for tid in ids]}))
            with mock.patch.object(autotune.sim, "measure_many", fake_measure), \
                    mock.patch.object(autotune, "CONFIGS", root), \
                    mock.patch.object(autotune, "RESULTS", root), \
                    mock.patch("builtins.print"):
                status = autotune.main(["--cases", str(root / "dev.json"),
                                        "--heldout", str(root / "held.json"),
                                        "--guard", str(root / "guard.json"),
                                        "--group", "family", "--name", "test"])
            self.assertEqual(status, 0)
            report = json.loads((root / "autotune/test.json").read_text())
            self.assertEqual(report["guard_mode"], "off")
            self.assertEqual(report["groups"]["all"]["guard_observations"][0]["stale"], 1)
            self.assertEqual(report["groups"]["all"]["dev_audit"]["runs"], 1)
            self.assertEqual(report["heldout"]["tuned(per family)"]["audit_summary"]["runs"], 1)

    def test_off_keeps_error_counts_without_rejecting(self):
        rows = [{"task": "a", "ok": True, "rounds": 5, "requests": 5,
                 "context_bytes": 5, "stale": 3, "stale_values": 2,
                 "after_revocation": 1, "audit_check_failed": 0,
                 "audit_measured": True, "audited_deliveries": 6,
                 "answer_accuracy_measured": False, "answers": 1, "answers_ok": 1}]
        with mock.patch.object(autotune.sim, "measure_many", return_value=rows):
            result = autotune.evaluate(resolve("unified_team"), ["a"],
                                       {"a": {m: 10 for m in autotune.METRICS}}, 1, False)
        self.assertFalse(result["rejected"])
        self.assertEqual(result["audit_summary"]["stale_values"], 2)
        self.assertEqual(result["audit_summary"]["after_revocation"], 1)
        self.assertIsNone(result["audit_summary"]["wrong_answers"])
        self.assertEqual(result["observations"], rows)

    def test_guard_on_rejects_the_stale_candidate(self):
        best, result, _ = run(enforce=True)
        self.assertNotEqual(get_value(best, "publish.max_items"), 24)
        self.assertFalse(result["unsafe"])

    def test_guard_off_keeps_it_and_reports_it(self):
        best, result, journal = run(enforce=False)
        self.assertEqual(get_value(best, "publish.max_items"), 24)
        self.assertTrue(result["unsafe"])
        self.assertFalse(result["rejected"])
        self.assertEqual(result["guard_bad"], GUARD)
        self.assertEqual(journal[1]["picked"], "publish.max_items=24")
        self.assertTrue(journal[1]["unsafe"])


if __name__ == "__main__":
    unittest.main()
