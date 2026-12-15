"""Same-turn refresh through the real local Host with a scripted model."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from exp_core import runner
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent
from exp_core.scheduler_policy import resolve
from exp_core.settings import CONFIGS


class SameTurnRefresh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = load_tasks()

    def replay(self, task, mode):
        if mode == "default":
            policy = {"scheduler": {"base": "unified_team",
                                    "overrides": {"session": {"confirm_sign_in": "turn"}}}}
        else:
            policy = json.loads((CONFIGS / "experiments" / f"demand-{mode}.json").read_text())
        with tempfile.TemporaryDirectory() as root, patch("builtins.print"), patch.object(
                runner, "generate", scripted_agent(task)):
            row = runner.run_task("lab", task["id"], "scripted-reference", "ours", Path(root),
                                  policy=policy, case_id=task["id"], case_split="diagnostic",
                                  max_steps=64, lab_options={"observe_reads": True})
        self.assertEqual(row["status"], "completed", row.get("error"))
        self.assertFalse(row.get("budget_exhausted"))
        return row

    def test_prior_default_is_unchanged_and_candidates_handle_midturn_deposit(self):
        self.assertNotIn("refresh_in_turn", resolve("unified_team")["ttl"])
        task = self.tasks["time-midturn-contract-drift"]
        old = self.replay(task, "default")
        self.assertIn("again 500", old["turn_answers"][0])
        self.assertFalse(old["task_success"])
        for mode in ("recheck", "repeat"):
            row = self.replay(task, mode)
            self.assertTrue(row["task_success"])
            self.assertIn("again 700", row["turn_answers"][0])
            self.assertEqual(row["delivery"]["stale"], [])
            self.assertEqual(row["mcp_requests"], old["mcp_requests"] + 1)

    def test_unrequested_repeat_and_batch_duplicates(self):
        task = copy.deepcopy(self.tasks["lab-repeat-read"])
        # The first turn contains no request to recheck. Repeat the same read
        # twice within ONE later model decision, after its original result.
        first = task["gold"][0]["steps"]
        check = first[1][0]
        first.append([dict(check, **{"as": alias}) for alias in ("new", "again")])
        for mode in ("recheck", "repeat"):
            row = self.replay(task, mode)
            events = [e for e in row["read_observation"]["events"]
                      if e["turn"] == 0 and e["repeat"]]
            self.assertEqual([e["server_requests"] for e in events],
                             [int(mode == "repeat"), 0])
