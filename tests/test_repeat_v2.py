import json
import unittest

from exp_core.read_observation import ReadObservation


class VerifiedReads(unittest.TestCase):
    def setUp(self):
        self.obs = ReadObservation()

    def call(self, value=10, *, truth=10, step=1, now=0, subject="a", scope="s",
             epochs=(1, 1), recheck=False, context=None, fresh="slow", speaker="a", hit=False):
        context = context or self.obs.decision(turn=0, step=step, speaker=speaker, task=0,
                                               compact=False, recheck=recheck,
                                               published={}, cache_versions={})
        event = self.obs.before(context, identity=json.dumps([scope, "read", {}]),
                                subject=subject, name="read", arguments={},
                                truth=lambda *_: truth if isinstance(truth, dict)
                                else {"ok": True, "value": truth},
                                fresh_class=fresh, now=now, world_step=step, epochs=epochs)
        self.obs.after(event, value, server_requests=int(not hit), m2_hit=hit, end_epochs=epochs)
        return event["repeat_reason"]

    def test_failures_do_not_supply_reusable_values(self):
        self.call({"error": "business_error"})
        self.assertEqual(self.call({"error": "business_error"}), "retry_after_failure")
        self.assertEqual(self.call(), "retry_after_failure")
        self.assertEqual(self.call({"error": "timeout"}), "current_failure")
        self.assertEqual(self.obs.result()["verified_repeat_reads"], 0)

    def test_truth_and_reuse_conditions(self):
        for params, reason in [
            ({}, "verified"), ({"truth": 12}, "value_changed"), ({"value": 11}, "value_changed"),
            ({"truth": {"ok": False}}, "unknown"),
            ({"truth": {"ok": False, "error_code": "unauthorized"}}, "unauthorized"),
            ({"subject": "b"}, "first"), ({"scope": "b"}, "first"),
            ({"recheck": True}, "explicit_recheck"), ({"epochs": (2, 1)}, "epoch_changed"),
            ({"epochs": (1, 2)}, "epoch_changed"), ({"step": 25}, "expired"),
            ({"step": 24}, "verified"), ({"now": 600}, "expired"),
            ({"fresh": "volatile"}, "fresh_read_required"), ({"fresh": "strict"}, "fresh_read_required"),
            ({"value": {"x": {"_omitted": True}}}, "incomplete")]:
            with self.subTest(params=params):
                self.obs = ReadObservation()
                self.call()
                self.assertEqual(self.call(**params), reason)

    def test_batch_and_visibility(self):
        context = self.obs.decision(turn=0, step=0, speaker="a", task=0, compact=False,
                                    recheck=False, published={}, cache_versions={})
        self.call(context=context)
        self.assertEqual(self.call(context=context), "same_decision")
        self.assertEqual(self.call(speaker="b"), "verified")
        self.assertEqual(self.obs.result()["visible_verified_reads"], 0)
        self.assertEqual(self.call(speaker="b"), "verified")
        self.assertEqual(self.obs.result()["visible_verified_reads"], 1)

    def test_hit_does_not_extend_the_deadline(self):
        self.call(step=1)
        self.assertEqual(self.call(step=20, hit=True), "verified")
        self.assertEqual(self.call(step=25), "expired")

    def test_same_reference_script_with_and_without_a_host_cache(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from exp_core import runner
        from exp_core.lab.harness import load_tasks
        from exp_core.lab.selfcheck import scripted_agent
        task = load_tasks()["lab-repeat-read"]
        for arm in ("bare", "ours"):
            with tempfile.TemporaryDirectory() as root, patch("builtins.print"), patch.object(
                    runner, "generate", scripted_agent(task)):
                row = runner.run_task("lab", task["id"], "scripted-reference", arm, Path(root),
                                      case_id=task["id"], case_split="diagnostic",
                                      max_steps=64, lab_options={"observe_reads": True})
            self.assertEqual(row["status"], "completed", row.get("error"))
            self.assertTrue(row["task_success"])
            self.assertEqual(row["read_calls"], 6)
            self.assertEqual(row["repeat_counts"], {"verified": 2, "explicit_recheck": 1})
            self.assertEqual(row["avoidable_repeat_reads"], 2)
