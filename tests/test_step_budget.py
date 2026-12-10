"""One step budget per task: the configuration asks, the task answers.

A flat cap truncates the long tasks in the first turn, where the stores are
still empty, so both arms lose the end of the task (docs/stale-evaluation.md).
``max_steps: "reference"`` takes the budget from the task's own reference
solution instead; a configuration that names a number keeps the flat cap.
"""
import argparse
import glob
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core import matrix, runner  # noqa: E402
from exp_core.lab import budget  # noqa: E402
from exp_core.lab.evaluation import execution_counts, script_budget  # noqa: E402
from exp_core.lab.harness import load_tasks  # noqa: E402
from exp_core.lab.selfcheck import SEED, scripted_agent  # noqa: E402

TASKS = load_tasks()
LONG = "recon-bfcl-38-combo"  # a smoke case whose reference needs more than the floor


class Formula(unittest.TestCase):
    def test_a_step_may_sign_in_again_and_retry_and_the_turn_ends_in_an_answer(self):
        task = {"gold": [{"steps": [1, 2, 3, 4, 5, 6, 7]}, {"steps": [1, 2]}]}
        self.assertEqual(budget.turn_step_budget(task), 3 * 7 + 4)

    def test_short_tasks_keep_the_floor(self):
        self.assertEqual(budget.turn_step_budget({"gold": [{"steps": [1, 2]}]}),
                         budget.FLOOR)

    def test_a_task_without_a_reference_solution_keeps_the_floor(self):
        self.assertEqual(budget.turn_step_budget({}), budget.FLOOR)
        self.assertEqual(budget.task_budget("appworld", "whatever"), budget.FLOOR)
        self.assertEqual(budget.task_budget("lab", "no-such-task"), budget.FLOOR)

    def test_the_model_free_measurements_use_the_same_formula(self):
        for task_id in (LONG, "recon-tau2-1-combo"):
            self.assertEqual(script_budget(TASKS[task_id]),
                             budget.task_budget("lab", task_id))


class Ceiling(unittest.TestCase):
    """A budget is bounded by what a selected case can need, so one runaway
    task cannot spend a quota on its own."""

    def test_the_ceiling_follows_the_selection_rule(self):
        from data import select_sets
        self.assertEqual(budget.SELECTED_TURN_CAP, select_sets.TURN_CAP)
        self.assertEqual(budget.CEILING, 3 * select_sets.TURN_CAP + 4)

    def test_a_task_longer_than_selection_admits_stops_at_the_ceiling(self):
        task = {"gold": [{"steps": [0] * 152}]}
        self.assertEqual(budget.turn_step_budget(task, ceiling=budget.CEILING),
                         budget.CEILING)

    def test_the_model_free_replays_stay_unbounded(self):
        """They cost no quota, and their numbers should not move with this."""
        task = {"gold": [{"steps": [0] * 152}]}
        self.assertEqual(budget.turn_step_budget(task), 3 * 152 + 4)
        self.assertEqual(script_budget(task), 3 * 152 + 4)
        long_task = next(tid for tid, t in TASKS.items()
                         if script_budget(t) > budget.CEILING)
        self.assertEqual(budget.task_budget("lab", long_task), budget.CEILING)

    def test_no_selected_case_reaches_the_ceiling(self):
        cases = json.loads((ROOT / "data" / "main-v3-cases.json").read_text())
        cases = cases["cases"] if isinstance(cases, dict) else cases
        for case in cases:
            self.assertLess(budget.task_budget("lab", case["task_id"]),
                            budget.CEILING, case["case_id"])


class Setting(unittest.TestCase):
    def test_reference_or_a_positive_count(self):
        self.assertEqual(budget.setting("reference"), budget.REFERENCE)
        self.assertEqual(budget.setting("16"), 16)
        self.assertEqual(budget.setting(24), 24)
        for bad in ("0", "-3", "none"):
            with self.assertRaises((ValueError, argparse.ArgumentTypeError)):
                budget.setting(bad)

    def test_resolution_reads_the_task_only_for_reference(self):
        self.assertEqual(budget.resolve(16, "lab", LONG), 16)
        self.assertEqual(budget.resolve("reference", "lab", LONG),
                         budget.turn_step_budget(TASKS[LONG]))
        self.assertGreater(budget.resolve("reference", "lab", LONG), budget.FLOOR)


class Planning(unittest.TestCase):
    """The budget reads the task, so a case's arms are still paired."""

    @staticmethod
    def jobs(max_steps):
        cases = json.loads((ROOT / "data" / "smoke-v3-cases.json").read_text())
        cases = cases["cases"] if isinstance(cases, dict) else cases
        return matrix.build_jobs(cases, ["bare", "ours"], execution_settings={
            "model": "m", "max_steps": max_steps, "delay_ms": 20, "jitter_ms": 5,
            "seed": SEED, "workers": 1})

    def test_every_arm_of_a_case_runs_the_same_budget(self):
        per_case = {}
        for job in self.jobs("reference"):
            per_case.setdefault(job["case_id"], set()).add(job["max_steps"])
        self.assertTrue(per_case)
        for case_id, budgets in per_case.items():
            self.assertEqual(len(budgets), 1, case_id)
            self.assertEqual(budgets.pop(),
                             budget.task_budget("lab", case_id))

    def test_a_flat_cap_stays_flat_and_is_a_different_run_configuration(self):
        flat, reference = self.jobs(budget.FLOOR), self.jobs("reference")
        self.assertEqual({job["max_steps"] for job in flat}, {budget.FLOOR})
        self.assertGreater(max(job["max_steps"] for job in reference), budget.FLOOR)
        self.assertNotEqual(flat[0]["run_config_sha256"],
                            reference[0]["run_config_sha256"])


class ThroughTheRunner(unittest.TestCase):
    @staticmethod
    def run_once(task_id, max_steps):
        with tempfile.TemporaryDirectory() as temp:
            with mock.patch.object(runner, "generate", scripted_agent(TASKS[task_id])), \
                    mock.patch("builtins.print"):
                runner.run_task("lab", task_id, "scripted", "bare", Path(temp),
                                max_steps=max_steps, case_id=task_id,
                                case_split="dev", seed=SEED)
            return json.loads(Path(glob.glob(f"{temp}/*.result.json")[0]).read_text())

    def test_the_run_records_what_was_asked_for_and_what_it_got(self):
        row = self.run_once(LONG, budget.REFERENCE)
        self.assertEqual(row["step_budget"], budget.REFERENCE)
        self.assertEqual(row["max_steps_per_turn"],
                         budget.turn_step_budget(TASKS[LONG]))
        self.assertTrue(execution_counts(row)["ok"], row.get("error"))

    def test_too_short_a_cap_truncates_the_task_and_is_not_a_completed_run(self):
        row = self.run_once(LONG, 3)
        self.assertEqual(row["step_budget"], 3)
        self.assertEqual(row["max_steps_per_turn"], 3)
        self.assertTrue(row["budget_exhausted"])
        self.assertFalse(execution_counts(row)["ok"])


if __name__ == "__main__":
    unittest.main()
