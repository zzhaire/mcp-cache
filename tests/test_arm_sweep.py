"""The comparison arms the paper needs can all be asked for (2026-12-10)."""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location(
        "arm_sweep", ROOT / "scripts" / "arm_sweep.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Arms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load()

    def test_every_arm_has_its_own_label_and_a_paper_row(self):
        labels = [arm[0] for arm in self.module.ARMS]
        self.assertEqual(len(labels), len(set(labels)))
        for label, paper, says, args in self.module.ARMS:
            self.assertTrue(paper and says, label)
            self.assertIn("--methods", args, label)

    def test_the_policy_files_the_arms_name_are_there(self):
        from exp_core.matrix import load_ours_policy
        for label, _, _, args in self.module.ARMS:
            if "--ours-policy-file" not in args:
                continue
            path = ROOT / args[args.index("--ours-policy-file") + 1]
            self.assertTrue(path.is_file(), f"{label}: {path} 不在")
            # Parses the way a run would read it.
            self.assertIsInstance(load_ours_policy(path), dict)

    def test_a_policy_arm_asks_for_ours_only(self):
        """Otherwise the config's own methods ride along and bare runs twice."""
        for label, _, _, args in self.module.ARMS:
            if "--ours-policy-file" in args:
                self.assertEqual(args[:2], ["--methods", "ours"], label)

    def test_the_method_names_resolve(self):
        from exp_core.methods import resolve_arm
        for label, _, _, args in self.module.ARMS:
            name = args[args.index("--methods") + 1]
            self.assertIn("arm", resolve_arm(name), label)

    def test_the_subset_takes_one_case_per_store_family(self):
        config = json.loads((ROOT / "configs/smoke-v4.json").read_text(encoding="utf-8"))
        cases = self.module.subset(config["manifest"], 1)
        families = {"combo" if len(c["stores"]) > 1 else c["stores"][0] for c in cases}
        self.assertEqual(families, {"combo", "M1", "M2", "M3", "M4"})
        self.assertEqual(len(cases), 5)
        # Datasets rotate, so five families still touch all three benchmarks.
        self.assertEqual(len({c["source_dataset"] for c in cases}), 3)

    def test_the_cheap_pick_takes_shorter_reference_solutions(self):
        """A smoke proves the arm runs; the long cases cost several times more."""
        from exp_core.lab.budget import task_budget
        config = json.loads((ROOT / "configs/smoke-v4.json").read_text(encoding="utf-8"))
        def budgets(pick):
            return sorted(task_budget(c["dataset"], c["task_id"])
                          for c in self.module.subset(config["manifest"], 1, pick))
        self.assertLessEqual(sum(budgets("cheap")), sum(budgets("order")))
        # Both ways still rotate the datasets and cover every family.
        for pick in ("cheap", "order"):
            cases = self.module.subset(config["manifest"], 1, pick)
            self.assertEqual(len({c["source_dataset"] for c in cases}), 3, pick)
            self.assertEqual(len(cases), 5, pick)

    def test_more_than_one_case_per_family_does_not_repeat_a_case(self):
        config = json.loads((ROOT / "configs/smoke-v4.json").read_text(encoding="utf-8"))
        cases = self.module.subset(config["manifest"], 2)
        self.assertEqual(len(cases), 10)
        self.assertEqual(len({c["case_id"] for c in cases}), 10)


if __name__ == "__main__":
    unittest.main()
