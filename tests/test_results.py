"""Run with python -m unittest discover -s tests from the checkout root."""

import json
import unittest
from collections import Counter
from pathlib import Path

import report

ROOT = Path(__file__).resolve().parents[1]


class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = report.report()

    def test_checksums(self):
        report.verify_files()

    def test_case_manifests(self):
        for suite, num_cases, num_arms in (
            ("main", 294, 8),
            ("ablation", 96, 7),
            ("stability", 20, 20),
            ("stress", 84, 2),
        ):
            cases = json.loads((ROOT / "experiments" / f"{suite}.json").read_text())["cases"]
            self.assertEqual(len(cases), num_cases)
            actual = Counter(x["case"] for x in report.read(suite))
            self.assertEqual(actual, {x["case_id"]: num_arms for x in cases})
            if suite == "main":
                origins = Counter(
                    (r["source_dataset"], str(r["source_task_id"])) for r in cases
                )
                self.assertEqual(len(origins), 98)
                self.assertEqual(set(origins.values()), {3})

    def test_main(self):
        main = self.result["main"]
        self.assertEqual(len(main), 8)
        ours = main["Ours"]
        self.assertEqual(
            (ours["total"], ours["remote"], ours["correct"]), (48759109, 7282, 3583)
        )
        self.assertEqual(main["Full Static Cache"]["remote"] - ours["remote"], 385)
        gains = self.result["savings"]["B0"]
        self.assertEqual(
            (round(gains["tokens_pct"], 2), round(gains["remote_pct"], 2)), (28.01, 29.05)
        )

    def test_paired_validation_rejects_corruption(self):
        rows = report.read("main")
        with self.assertRaises(ValueError):
            report.panel(rows + [rows[0]], 294, 3607)
        rows[0]["inputs"] = "0"
        with self.assertRaises(ValueError):
            report.panel(rows, 294, 3607)

    def test_ablation(self):
        self.assertEqual(self.result["ablation"]["Ours"]["correct"], 1213)
        effects = self.result["change_from_full"]
        self.assertEqual(round(effects["NoStateB0"]["tokens_pct"], 2), 52.76)
        self.assertEqual(round(effects["DiscloseOnly"]["remote_pct"], 2), 11.78)
        self.assertEqual(round(effects["NoWriteInvalidation"]["accuracy_pp"], 2), -3.85)
        self.assertEqual(
            self.result["disclosure"],
            dict(decisions=1519, publish_bytes=0, catalog_expansion=0, M2=437),
        )
        self.assertEqual(
            self.result["invalidation"]["NoWriteInvalidation"],
            dict(returns=24, references=52, cases_with_return=9, cases_with_either=13),
        )

    def test_rechecks(self):
        r = self.result["replay"]
        self.assertEqual(
            (r["Ours"]["target_checks"], r["Full Static Cache"]["target_checks"]), (26, 4)
        )
        self.assertEqual((r["Ours"]["local"], r["Ours"]["forwarded"]), (406, 466))
        self.assertEqual(round(r["B0"]["avoidable_pct"], 2), 16.69)
        self.assertEqual(round(r["B0-P"]["unused_definition_pct"], 2), 75.28)

    def test_generalization(self):
        configs = self.result["generalization"]
        self.assertEqual(set(configs), set(["C1", "C2", "C3", "C4", "C5"]))
        for row in configs.values():
            self.assertEqual(row["totals"]["Ours"]["correct"], 238)
        self.assertAlmostEqual(
            configs["C5"]["savings"]["Full Static Cache"]["remote_pct"], -9.9338
        )

    def test_stability_and_change(self):
        r = self.result["stability"]
        self.assertEqual(r["both_lower"], 15)
        self.assertEqual((r["Ours"]["correct"], r["B0"]["correct"]), (2323, 2188))
        self.assertEqual(round(r["total"]["mean_pct"], 2), 28.47)
        self.assertEqual(round(r["remote"]["mean_pct"], 2), 22.29)
        self.assertEqual(self.result["state"]["Ours"]["all"], 42)
        self.assertEqual(self.result["state"]["Full Static Cache"]["all"], 10)

    def test_stress(self):
        r = self.result["stress"]
        self.assertEqual(r["totals"]["Ours"]["correct"], 2475)
        self.assertEqual(len(r["seconds_saved"]), 10)
        self.assertEqual(round(r["seconds_saved"]["300"], 2), 4.10)
        self.assertEqual(round(r["levels"]["tools"]["320"]["tokens_pct"], 1), 85.8)

    def test_original_cohorts(self):
        samples = self.result["original"]
        self.assertEqual(round(samples["initial"]["savings"]["remote_pct"], 2), -15.46)
        self.assertEqual(samples["paired_complete"]["totals"]["Ours"]["correct"], 19)
        self.assertEqual(samples["post_hoc"]["totals"]["Ours"]["correct"], 20)
        ids = report.group(report.read("original_ids"), "sample")
        for sample in samples:
            self.assertEqual(len(ids[sample]), 30)
            self.assertEqual(
                {r["case"] for r in ids[sample]},
                {r["case"] for r in report.read("original") if r["sample"] == sample},
            )
