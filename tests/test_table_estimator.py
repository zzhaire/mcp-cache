"""How the three main metrics are computed, locked down.

The metrics themselves did not change on 12-10 -- tokens, requests sent to the
server, model calls -- but three things about how they are computed did, after
the 12-09 smoke tables were re-derived:

* the change is a paired per-case median, not the change of two means;
* ``tokens`` is the prompt as actually sent, not ``input_tokens``;
* a case either arm was cut off on is left out of the cost comparison.

Each of those changed a published number by more than the effect being
claimed, so each gets a test.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.lab import table  # noqa: E402

OURS = {"scheduler_preset": "unified", "scheduler_policy_sha256": "a" * 64}


def write(folder, name, method, task, **fields):
    row = {"dataset": "lab", "status": "completed", "model": "m", "method": method,
           "task_id": task, "active_time_s": 10.0, "input_tokens": 1000,
           "cached_input_tokens": 0, "output_tokens": 0, "mcp_requests": 20,
           "model_calls": 0, "code_sha256": "c" * 64,
           "oracle": {"verdict": "pass", "checks": []}, **fields}
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row), encoding="utf-8")


class PairedNotMeanRatio(unittest.TestCase):
    def test_one_large_case_cannot_carry_the_change(self):
        """The 12-09 shape: three small cases where ours is dearer, one large
        case where it is cheaper. A mean ratio reports a saving; the paired
        median reports the loss the three cases agree on.
        """
        with tempfile.TemporaryDirectory() as temp:
            for index in range(3):
                write(temp, f"s{index}/bare.result.json", "bare", f"small-{index}",
                      mcp_requests=10)
                write(temp, f"s{index}/ours.result.json", "ours", f"small-{index}",
                      mcp_requests=12, **OURS)
            write(temp, "big/bare.result.json", "bare", "big", mcp_requests=1000)
            write(temp, "big/ours.result.json", "ours", "big", mcp_requests=500, **OURS)
            runs, _, _ = table.load([temp])
        record = {r["method"]: r for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        mean_ratio = (sum([12, 12, 12, 500]) / sum([10, 10, 10, 1000]) - 1) * 100
        self.assertLess(mean_ratio, -45, "the fixture should fool a mean ratio")
        self.assertAlmostEqual(record["requests_pct"], 20.0, places=6)

    def test_the_median_is_over_cases_not_runs(self):
        """Repetitions of one case are averaged first, so a case with more
        repetitions does not weigh more."""
        with tempfile.TemporaryDirectory() as temp:
            write(temp, "a/bare.result.json", "bare", "case-a", mcp_requests=10)
            for index in range(4):
                write(temp, f"a/ours{index}.result.json", "ours", "case-a",
                      mcp_requests=20 if index else 4, **OURS)
            write(temp, "b/bare.result.json", "bare", "case-b", mcp_requests=10)
            write(temp, "b/ours.result.json", "ours", "case-b", mcp_requests=5, **OURS)
            runs, _, _ = table.load([temp])
        record = {r["method"]: r for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        # case-a averages to 16 (+60%), case-b is 5 (-50%); median of the two.
        self.assertAlmostEqual(record["requests_pct"], (0.60 - 0.50) / 2 * 100, places=6)


class PromptTokens(unittest.TestCase):
    def test_tokens_are_the_prompt_as_sent_not_input_tokens(self):
        """``input_tokens`` counts a re-sent prompt twice. The row carries what
        is needed to rebuild the prompt: misses + cache writes + the floor per
        turn."""
        row = {"input_tokens": 49434, "cached_input_tokens": 25606, "model_calls": 1}
        # The worked example from the 12-10 audit: two requests in one turn,
        # 25,008 tokens of prompt actually sent.
        self.assertEqual(table.prompt_tokens(row), 49434 - 25606 + 1180)
        self.assertEqual(table.prompt_tokens(row), 25008)

    def test_a_stored_prompt_count_is_preferred(self):
        """Runs since 12-10 record it; the rebuild is only for older rows."""
        self.assertEqual(table.prompt_tokens(
            {"prompt_tokens": 7, "input_tokens": 10 ** 9, "model_calls": 3}), 7)

    def test_the_report_resolves_it_on_an_old_row(self):
        """The paper's own gate reads this metric too, and the 12-09 rows have
        no such field: it has to be rebuilt there as well."""
        from exp_core import report
        self.assertEqual(
            report.metric({"input_tokens": 49434, "cached_input_tokens": 25606,
                           "model_calls": 1}, "prompt_tokens"), 25008)
        self.assertIn("prompt_tokens", report.SUM_METRICS)
        self.assertIn("input_tokens", report.CSV_COLUMNS,
                      "the provider's own count stays, for comparability")

    def test_the_metric_uses_it(self):
        with tempfile.TemporaryDirectory() as temp:
            write(temp, "a/bare.result.json", "bare", "case-a",
                  input_tokens=49434, cached_input_tokens=25606, model_calls=1,
                  output_tokens=500)
            runs, _, _ = table.load([temp])
        record = table.compare(runs["m"], "bare")[0]
        self.assertEqual(record["tokens"], 25008 + 500)


class Censoring(unittest.TestCase):
    def test_a_cut_off_case_leaves_the_cost_comparison(self):
        """Either arm running out of steps censors that case for both."""
        with tempfile.TemporaryDirectory() as temp:
            write(temp, "a/bare.result.json", "bare", "case-a", mcp_requests=10)
            write(temp, "a/ours.result.json", "ours", "case-a", mcp_requests=5, **OURS)
            write(temp, "b/bare.result.json", "bare", "case-b", mcp_requests=10,
                  budget_exhausted=True)
            write(temp, "b/ours.result.json", "ours", "case-b", mcp_requests=1, **OURS)
            runs, _, _ = table.load([temp])
        record = {r["method"]: r for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        self.assertEqual((record["cases"], record["priced_cases"]), (2, 1))
        # Only case-a prices: -50%. Keeping case-b would read -72.5%.
        self.assertAlmostEqual(record["requests_pct"], -50.0, places=6)

    def test_the_method_s_own_truncations_are_counted(self):
        with tempfile.TemporaryDirectory() as temp:
            write(temp, "a/bare.result.json", "bare", "case-a")
            write(temp, "a/ours.result.json", "ours", "case-a",
                  budget_exhausted=True, **OURS)
            runs, _, _ = table.load([temp])
        record = {r["method"]: r for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        self.assertEqual(record["exhausted"], 1)
        self.assertEqual(record["priced_cases"], 0)

    def test_correctness_keeps_every_case(self):
        """Not finishing is a real failure, not a censored measurement."""
        with tempfile.TemporaryDirectory() as temp:
            write(temp, "a/bare.result.json", "bare", "case-a")
            write(temp, "a/ours.result.json", "ours", "case-a", **OURS)
            write(temp, "b/bare.result.json", "bare", "case-b")
            write(temp, "b/ours.result.json", "ours", "case-b",
                  budget_exhausted=True, **OURS)
            runs, _, _ = table.load([temp])
        record = {r["method"]: r for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        self.assertEqual(record["runs"], 2, "both runs still count for correctness")


class IncompleteUsage(unittest.TestCase):
    def test_a_row_whose_usage_never_arrived_is_not_counted(self):
        """``usage_unknown_attempts`` means the token counts are short by one
        model attempt; ours/scientist.py drops such rows and so does this."""
        with tempfile.TemporaryDirectory() as temp:
            write(temp, "a/bare.result.json", "bare", "case-a")
            write(temp, "a/ours.result.json", "ours", "case-a",
                  usage_unknown_attempts=1, **OURS)
            runs, errors, _ = table.load([temp])
        self.assertNotIn("ours[unified]", runs["m"])
        self.assertEqual(errors[("m", "ours")], 1)


class SmallSampleHonesty(unittest.TestCase):
    def test_six_tasks_cannot_give_a_fine_interval(self):
        """462 distinct resamples, so an endpoint near zero is quantisation."""
        self.assertEqual(table.distinct_resamples(6), 462)
        self.assertEqual(table.distinct_resamples(1), 1)

    def test_the_sign_test_floor_at_six_tasks(self):
        """0.031 is the smallest two-sided p six tasks can produce -- the most
        a single repetition can ever show."""
        self.assertAlmostEqual(table.sign_test(6, 0), 2 / 64)
        self.assertAlmostEqual(table.sign_test(3, 3), 1.0)
        self.assertIsNone(table.sign_test(0, 0))

    def test_the_table_warns_when_the_tasks_are_few(self):
        with tempfile.TemporaryDirectory() as temp:
            for index in range(2):
                write(temp, f"{index}/bare.result.json", "bare",
                      f"recon-bfcl-17{index}-catalog")
                write(temp, f"{index}/ours.result.json", "ours",
                      f"recon-bfcl-17{index}-catalog", mcp_requests=10, **OURS)
            runs, errors, _ = table.load([temp])
        text = table.render(runs, errors)
        self.assertIn("区间精度警告", text)
        self.assertIn("增加原任务", text)



class RepeatSpread(unittest.TestCase):
    """The guard that makes a change say whether it is reportable.

    12-09 reported four related-work arms' token and turn changes of 5-10%
    from one repetition each. Their spread between repetitions, measured on
    12-10, was 9-16 points: the same ``rw_merchant`` read -13.7% and +2.1% on
    the same cases, config, budget and policies. One repetition cannot show
    its own spread, so a change measured once is unverified, not confirmed.
    """

    def _two_repeats(self, temp, ours_first, ours_second):
        for rep, value in (("rep0", ours_first), ("rep1", ours_second)):
            write(temp, f"{rep}/a/bare.result.json", "bare", "case-a", mcp_requests=10)
            write(temp, f"{rep}/a/ours.result.json", "ours", "case-a",
                  mcp_requests=value, **OURS)
        return table.load([temp])

    def test_a_repetition_is_recognised_from_its_folder(self):
        self.assertEqual(table.repeat_of("/r/rep2/x/a.result.json", "/r"), "r/rep2")
        self.assertEqual(table.repeat_of("/r/x/a.result.json", "/r"), "r")

    def test_a_change_inside_its_own_spread_is_not_reportable(self):
        """-20% and +0% average to about -10%, but swing 20 points."""
        with tempfile.TemporaryDirectory() as temp:
            runs, _, _ = self._two_repeats(temp, 8, 10)
        record = {r["method"]: r
                  for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        self.assertEqual(record["repeats"], 2)
        self.assertAlmostEqual(record["requests_spread"], 20.0, places=6)
        self.assertIs(record["requests_ok"], False)

    def test_a_change_clearing_its_spread_is_reportable(self):
        with tempfile.TemporaryDirectory() as temp:
            runs, _, _ = self._two_repeats(temp, 5, 6)
        record = {r["method"]: r
                  for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        self.assertAlmostEqual(record["requests_spread"], 10.0, places=6)
        self.assertIs(record["requests_ok"], True)

    def test_one_repetition_is_unverified_not_confirmed(self):
        with tempfile.TemporaryDirectory() as temp:
            write(temp, "a/bare.result.json", "bare", "case-a", mcp_requests=10)
            write(temp, "a/ours.result.json", "ours", "case-a", mcp_requests=1, **OURS)
            runs, _, _ = table.load([temp])
        record = {r["method"]: r
                  for r in table.compare(runs["m"], "bare")}["ours[unified]"]
        self.assertEqual(record["repeats"], 1)
        self.assertIsNone(record["requests_spread"])
        self.assertIsNone(record["requests_ok"], "-90% from one run is unverified")

    def test_the_mark_reaches_the_table(self):
        with tempfile.TemporaryDirectory() as temp:
            runs, errors, _ = self._two_repeats(temp, 8, 10)
            text = table.render(runs, errors)
        self.assertIn("⚠", text)
        self.assertIn("（±20）", text)
        self.assertIn("未经验证", text)

    def test_reportable_needs_both_numbers(self):
        self.assertIsNone(table.reportable(None, 5.0))
        self.assertIsNone(table.reportable(-5.0, None))
        self.assertIs(table.reportable(-5.0, 4.0), True)
        self.assertIs(table.reportable(-5.0, 6.0), False)

if __name__ == "__main__":
    unittest.main()
