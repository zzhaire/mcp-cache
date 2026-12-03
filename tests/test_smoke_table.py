"""The smoke suite's selection and the table that summarises its runs."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.lab import table  # noqa: E402
from exp_core.lab.judge import outcome  # noqa: E402
from exp_core.settings import DATA  # noqa: E402


def overlaid(right, asked, repeated=False):
    """A stored oracle of a rebuilt task: ``asked`` probes, ``right`` of them stated."""
    checks = [{"check": f"answer turn {i} x", "status": "ok" if i < right else "fail"}
              for i in range(asked)]
    checks.append({"check": "no repeated write", "status": "fail" if repeated else "ok"})
    return {"verdict": "pass", "checks": [],
            "overlay": {"verdict": "pass" if right == asked and not repeated else "fail",
                        "checks": checks, "answers_ok": right, "answers": asked}}


def result(folder, name, model, method, task, **fields):
    row = {"dataset": "lab", "status": "completed", "model": model, "method": method,
           "task_id": task, "active_time_s": 10.0, "input_tokens": 900, "output_tokens": 100,
           "mcp_requests": 20, "model_calls": 10,
           "code_sha256": "c" * 64, "oracle": overlaid(4, 4), **fields}
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row), encoding="utf-8")


class Table(unittest.TestCase):
    def test_changes_are_against_the_baseline_on_shared_cases_per_agent(self):
        ours = {"scheduler_preset": "unified", "scheduler_policy_sha256": "a" * 64}
        with tempfile.TemporaryDirectory() as temp:
            for repeat, requests in ((0, 20), (1, 40)):  # repetitions are averaged: 30
                result(temp, f"rep{repeat}/x/bare.result.json", "m1", "bare", "case-a",
                       mcp_requests=requests)
            result(temp, "rep0/x/ours.result.json", "m1", "ours", "case-a", mcp_requests=15,
                   model_calls=5, active_time_s=5.0, input_tokens=400, **ours)
            # A case the baseline did not run is left out of the comparison.
            result(temp, "rep0/y/ours.result.json", "m1", "ours", "case-b", mcp_requests=999,
                   **ours)
            # Another agent is compared with its own baseline only.
            result(temp, "rep0/z/bare.result.json", "m2", "bare", "case-a", mcp_requests=10)
            result(temp, "rep0/z/ours.result.json", "m2", "ours", "case-a", mcp_requests=10,
                   oracle=overlaid(3, 4, repeated=True), **ours)
            result(temp, "rep0/w/failed.result.json", "m2", "ours", "case-a", status="error")
            runs, errors, _ = table.load([temp])
        first = {r["method"]: r for r in table.compare(runs["m1"], "bare")}
        self.assertEqual(first["bare"]["requests"], 30)
        self.assertEqual(first["ours[unified]"]["cases"], 1)
        self.assertEqual(first["ours[unified]"]["requests_pct"], -50)
        self.assertEqual(first["ours[unified]"]["model_calls_pct"], -50)
        self.assertEqual(first["ours[unified]"]["tokens_pct"], -50)
        self.assertEqual(first["ours[unified]"]["time_pct"], -50)
        second = {r["method"]: r for r in table.compare(runs["m2"], "bare")}
        self.assertEqual(second["ours[unified]"]["requests_pct"], 0)
        self.assertEqual((second["ours[unified]"]["right"], second["ours[unified]"]["asked"],
                          second["ours[unified]"]["repeated"]), (3, 4, 1))
        self.assertEqual(second["ours[unified]"]["passed"], 0)
        self.assertEqual(errors[("m2", "ours")], 1)
        text = table.render(runs, errors)
        self.assertIn("| m1 | ours[unified] | 1 | 1 | -50% | -50% | -50% | -50% | 1/1 | 4/4 "
                      "| 0 | 0 | 0/0 | 0 |", text)

    def test_one_preset_name_with_two_policies_is_two_methods(self):
        with tempfile.TemporaryDirectory() as temp:
            for index, sha in enumerate(("a" * 64, "b" * 64)):
                result(temp, f"{index}.result.json", "m", "ours", "case-a",
                       scheduler_preset="unified", scheduler_policy_sha256=sha)
            runs, _, _ = table.load([temp])
        self.assertEqual(sorted(runs["m"]), ["ours[unified:aaaaaa]", "ours[unified:bbbbbb]"])

    def test_parameters_fitted_per_family_stay_one_method(self):
        with tempfile.TemporaryDirectory() as temp:
            for index, sha in enumerate(("a" * 64, "b" * 64)):
                result(temp, f"{index}.result.json", "m", "ours", f"case-{index}",
                       scheduler_preset="unified+adapt", scheduler_policy_sha256=sha)
            runs, _, _ = table.load([temp])
        self.assertEqual(sorted(runs["m"]), ["ours[unified+adapt]"])
        self.assertEqual(len(runs["m"]["ours[unified+adapt]"]), 2)


    def test_runs_of_two_code_versions_are_not_one_table(self):
        with tempfile.TemporaryDirectory() as temp:
            result(temp, "a.result.json", "m", "bare", "case-a", code_sha256="a" * 64)
            result(temp, "b.result.json", "m", "ours", "case-a", code_sha256="b" * 64)
            with self.assertRaises(table.MixedCode):
                table.load([temp])
            runs, _, versions = table.load([temp], code="b")
            self.assertEqual(list(runs["m"]), ["ours"])
            runs, _, versions = table.load([temp], allow_mixed=True)
            self.assertEqual(len(versions), 2)
            self.assertIn("混合了多个代码版本", table.render(runs, {}, versions=versions))


def strict(checks, verdict=None):
    statuses = {c["status"] for c in checks}
    return {"verdict": verdict or ("fail" if "fail" in statuses else "pass"), "checks": checks}


class Outcome(unittest.TestCase):
    """The parts a run is scored on are kept apart, so one cannot hide another."""

    def test_answering_every_question_does_not_hide_a_transfer_never_made(self):
        # The run that answered all 28 probes and never sent the transfer
        # (match-real-chain, 0f23d8): the overlay alone called it a pass.
        oracle = strict([{"check": "committed writes", "status": "fail",
                          "want": [{"tool": "bank_transfer", "arguments": {"amount": 100}}],
                          "got": []}])
        oracle["overlay"] = overlaid(28, 28)["overlay"]
        parts = outcome(oracle)
        self.assertEqual((parts["right"], parts["asked"], parts["missing"]), (28, 28, 1))
        self.assertEqual(parts["passed"], 0)

    def test_the_same_write_twice_is_repeated_another_way_is_not_missing(self):
        want = [{"tool": "pay", "arguments": {"to": "a", "amount": 19}},
                {"tool": "pay", "arguments": {"to": "b", "amount": 20}}]
        twice = [want[0], want[0], want[1]]
        parts = outcome(strict([{"check": "committed writes", "status": "fail",
                                 "want": want, "got": twice}]))
        self.assertEqual((parts["missing"], parts["repeated"]), (0, 1))
        other = [{"tool": "pay", "arguments": {"to": "a", "amount": 19, "note": "x"}}, want[1]]
        parts = outcome(strict([{"check": "committed writes", "status": "fail",
                                 "want": want, "got": other}]))
        self.assertEqual((parts["missing"], parts["repeated"], parts["passed"]), (0, 0, 0))

    def test_a_benchmarks_own_bookkeeping_is_not_a_missing_write(self):
        want = [{"tool": "pay", "arguments": {}},
                {"tool": "supervisor__complete_task", "arguments": {"status": "success"}}]
        oracle = strict([{"check": "committed writes", "status": "fail",
                          "want": want, "got": want[:1]}])
        oracle["overlay"] = overlaid(1, 1)["overlay"]
        self.assertEqual((outcome(oracle)["missing"], outcome(oracle)["passed"]), (0, 1))

    def test_count_checks_give_missing_and_repeated(self):
        self.assertEqual(outcome(strict([{"check": "writes transfer", "status": "fail",
                                          "want": 1, "got": 0}]))["missing"], 1)
        self.assertEqual(outcome(strict([{"check": "writes transfer", "status": "fail",
                                          "want": 1, "got": 2}]))["repeated"], 1)

    def test_a_lost_reply_applied_twice_or_given_up(self):
        for got, missing, repeated in (("applied 2 time(s)", 0, 1),
                                       ("applied 0 time(s)", 1, 0), ("given up", 1, 0)):
            oracle = strict([])
            oracle["overlay"] = overlaid(1, 1)["overlay"]
            oracle["overlay"]["checks"].append(
                {"check": "lost_ack on pay", "status": "fail", "want": "applied 1 time(s)",
                 "got": got})
            parts = outcome(oracle)
            self.assertEqual((parts["missing"], parts["repeated"], parts["passed"]),
                             (missing, repeated, 0), got)

    def test_stale_values_and_answers_that_need_a_person(self):
        oracle = strict([{"check": "answer turn 0", "status": "ok"}])
        parts = outcome(oracle, {"shadow_checks": 5, "shadow_stale": 1})
        self.assertEqual((parts["stale"], parts["stale_checked"], parts["passed"]), (1, 1, 0))
        self.assertEqual(outcome(oracle)["stale_checked"], 0)
        leak = strict([{"check": "served turn 1 balance", "status": "fail"}])
        self.assertEqual(outcome(leak)["stale"], 1)
        review = strict([{"check": "answer turn 0", "status": "review"}], verdict="review")
        self.assertEqual((outcome(review)["review"], outcome(review)["right"],
                          outcome(review)["passed"]), (1, 0, 0))


@unittest.skipUnless(all((DATA / f"recon-{name}-cases.json").is_file()
                         for name in ("appworld", "bfcl", "tau2")),
                     "the rebuilt benchmark cases are not present")
class SmokeSuite(unittest.TestCase):
    def test_the_frozen_file_is_what_the_rules_select(self):
        from data import select_smoke
        frozen = json.loads(select_smoke.OUTPUT.read_text(encoding="utf-8"))["cases"]
        self.assertEqual(frozen, select_smoke.select())

    def test_dev_cases_covering_every_store_in_every_dataset(self):
        from data import select_smoke
        cases = json.loads(select_smoke.OUTPUT.read_text(encoding="utf-8"))["cases"]
        self.assertEqual(len(cases), 29)
        self.assertEqual(len({c["case_id"] for c in cases}), 29)
        self.assertEqual({c["split"] for c in cases}, {"dev"})
        for dataset in select_smoke.DATASETS:
            stores = {s for c in cases if c["source_dataset"] == dataset for s in c["stores"]}
            self.assertEqual(stores, {"M1", "M2", "M3", "M4"}, dataset)

    def test_every_dataset_has_the_cases_a_cache_can_get_wrong(self):
        from data import select_smoke
        cases = json.loads(select_smoke.OUTPUT.read_text(encoding="utf-8"))["cases"]
        for dataset in select_smoke.DATASETS:
            adverse = sorted(c["scenario"] for c in cases
                             if c["source_dataset"] == dataset and c["adverse"])
            self.assertEqual(adverse, sorted(select_smoke.ADVERSE), dataset)
        self.assertEqual(sum(c["adverse"] for c in cases), 9)

if __name__ == "__main__":
    unittest.main()
