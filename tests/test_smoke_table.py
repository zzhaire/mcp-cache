"""The smoke suite's selection and the table that summarises its runs."""
import json
from collections import Counter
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
    def test_the_reuse_hint_splits_the_baseline_instead_of_averaging_it(self):
        """``bare`` with the hint and without it are two baselines.

        The hint is a run-level switch worth 5.7% of the prompt on its own, so
        pooling the two under one ``bare`` makes the denominator their mean --
        what the 12-10 ``v4-arms`` table did (one "bare" row, 9 cases, 18
        runs). ``--baseline bare`` has to keep meaning the arm with nothing.
        """
        ours = {"scheduler_preset": "unified", "scheduler_policy_sha256": "a" * 64}
        with tempfile.TemporaryDirectory() as temp:
            result(temp, "rep0/x/b0.result.json", "m1", "bare", "case-a",
                   mcp_requests=20, lab_options={"reuse_hint": False})
            result(temp, "rep0/x/b0p.result.json", "m1", "bare", "case-a",
                   mcp_requests=10, lab_options={"reuse_hint": True})
            result(temp, "rep0/x/ours.result.json", "m1", "ours", "case-a",
                   mcp_requests=10, lab_options={"reuse_hint": True}, **ours)
            runs, _, _ = table.load([temp])
        self.assertEqual(sorted(runs["m1"]),
                         ["bare[+hint]", "bare[-hint]", "ours[unified]"])
        rows = {r["method"]: r for r in table.compare(runs["m1"], "bare")}
        # Resolved to the arm with nothing, not to the mean of the two (15).
        self.assertEqual(rows["bare[-hint]"]["requests"], 20)
        self.assertEqual(rows["bare[-hint]"]["runs"], 1)
        self.assertEqual(rows["bare[+hint]"]["requests_pct"], -50)
        # ``ours`` ran one way only, so it is not split: only the method that
        # appears with the hint both on and off is.
        self.assertEqual(rows["ours[unified]"]["requests_pct"], -50)

    def test_one_hint_setting_keeps_the_plain_method_name(self):
        """A suite that ran one way is not split, so old tables read the same."""
        with tempfile.TemporaryDirectory() as temp:
            result(temp, "rep0/x/b0p.result.json", "m1", "bare", "case-a",
                   lab_options={"reuse_hint": True})
            result(temp, "rep0/y/b0p.result.json", "m1", "bare", "case-b",
                   lab_options={"reuse_hint": True})
            runs, _, _ = table.load([temp])
        self.assertEqual(sorted(runs["m1"]), ["bare"])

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
        # case 数 | 计价 case | 截断 | 重复 | 运行数, then the four metrics. One
        # repetition, so every change is marked "?": unverified, not confirmed.
        self.assertIn("| m1 | ours[unified] | 1 | 1 | 0 | 1 | 1 | "
                      "-50% ? | -50% ? | -50% ? | -50% ? "
                      "| 1/1 | 4/4 | 0 | 0 | 0/0 | 0 |", text)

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


class CostPerCorrect(unittest.TestCase):
    @staticmethod
    def runs(cost, right):
        cases = ("recon-bfcl-10-repeat_read", "recon-bfcl-10-gain_handoff",
                 "recon-tau2-1-external_volatile-2")
        return {case: [{"tokens": cost, "requests": cost / 10, "model_calls": cost / 100,
                        "right": right}] for case in cases}

    def test_cases_of_one_public_task_are_drawn_together(self):
        self.assertEqual(table.original_task("recon-bfcl-10-gain_handoff"), "recon-bfcl-10")
        self.assertEqual(table.original_task("recon-tau2-1-external_volatile-2"),
                         "recon-tau2-1")
        self.assertEqual(table.original_task("recon-appworld-22cc237_1-catalog"),
                         "recon-appworld-22cc237_1")
        self.assertEqual(table.original_task("lab-gain-relay"), "lab-gain-relay")

    def test_answering_less_is_not_counted_as_saving(self):
        methods = {"bare": self.runs(1000, 4), "ours": self.runs(800, 2)}
        record, = table.cost_per_correct(methods, "bare", draws=50)
        self.assertEqual((record["cases"], record["tasks"]), (3, 2))
        self.assertAlmostEqual(record["tokens_raw"][0], -20)
        self.assertAlmostEqual(record["tokens_per_correct"][0], 60)  # 400 vs 250 a right answer
        # Every case moves the same way, so the interval is the point.
        self.assertAlmostEqual(record["tokens_per_correct"][1], 60)
        self.assertAlmostEqual(record["tokens_per_correct"][2], 60)

    def test_no_right_answer_leaves_the_cost_per_correct_undefined(self):
        methods = {"bare": self.runs(1000, 4), "ours": self.runs(800, 0)}
        record, = table.cost_per_correct(methods, "bare", draws=10)
        self.assertIsNone(record["requests_per_correct"])
        self.assertIn("—", table._interval(record["requests_per_correct"]))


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
                         for name in ("appworld", "bfcl", "tau2"))
                     and (DATA / "main-cases.json").is_file(),
                     "the rebuilt benchmark cases or the case sets are not present")
class CaseSets(unittest.TestCase):
    """data/select_sets.py: main table, appendix overhead check, smoke suite."""

    @classmethod
    def setUpClass(cls):
        from data import select_sets
        cls.module = select_sets
        cls.sets = {name: json.loads(path.read_text(encoding="utf-8"))["cases"]
                    for name, path in select_sets.OUTPUTS.items()}

    def test_the_frozen_files_are_what_the_rules_select(self):
        selected, _ = self.module.select()
        for name in ("main", "appendix", "smoke"):
            self.assertEqual(self.sets[name], selected[name], name)

    def test_sizes(self):
        main, appendix, smoke = (self.sets[n] for n in ("main", "appendix", "smoke"))
        self.assertEqual(len(main), 208)
        self.assertEqual(len(appendix), 36)
        self.assertEqual(len(smoke), 26)
        sources = Counter(d for d, _ in {(c["source_dataset"], c["source_task_id"])
                                         for c in main})
        self.assertEqual(sources, {"appworld": 12, "bfcl": 20, "tau2": 20})

    def test_main_holds_only_the_mechanism_families(self):
        self.assertEqual({c["scenario"] for c in self.sets["main"]}, set(self.module.MAIN))
        self.assertEqual({c["scenario"] for c in self.sets["appendix"]},
                         {*self.module.APPENDIX, "gain_control"})
        self.assertEqual({c["scenario"] for c in self.sets["smoke"]},
                         {*self.module.MAIN, "gain_relay", "gain_control"})
        self.assertTrue(all(c["main"] for c in self.sets["main"]))

    def test_appendix_is_on_the_main_source_tasks(self):
        key = lambda c: (c["source_dataset"], c["source_task_id"])  # noqa: E731
        self.assertLessEqual({key(c) for c in self.sets["appendix"]
                              if c["source_dataset"] != "lab"},
                             {key(c) for c in self.sets["main"]})
        per_dataset = Counter(d for d, _ in {key(c) for c in self.sets["appendix"]
                                             if c["source_dataset"] != "lab"})
        self.assertTrue(all(n <= self.module.APPENDIX_SOURCES for n in per_dataset.values()))

    def test_no_source_task_is_shared_with_the_dev_side(self):
        held = {(c["source_dataset"], c["source_task_id"])
                for name in ("main", "appendix") for c in self.sets[name]
                if c["source_dataset"] != "lab"}
        smoke = {(c["source_dataset"], c["source_task_id"]) for c in self.sets["smoke"]
                 if c["source_dataset"] != "lab"}
        self.assertEqual(held & smoke, set())
        self.assertEqual({c["split"] for n in ("main", "appendix") for c in self.sets[n]
                          if c["source_dataset"] != "lab"}, {"heldout"})
        self.assertEqual({c["split"] for c in self.sets["smoke"]
                          if c["source_dataset"] != "lab"}, {"dev"})

    def test_source_tasks_seen_before_the_freeze_are_left_out(self):
        for name in ("main", "appendix"):
            for case in self.sets[name]:
                if case["source_dataset"] == "lab":
                    continue
                self.assertNotIn(case["source_task_id"],
                                 self.module.TOUCHED[case["source_dataset"]])

    def test_reference_solutions_fit_the_step_caps(self):
        from exp_core.lab.harness import load_tasks
        tasks = load_tasks()
        for name, items in self.sets.items():
            # Every set uses FIRST_TURN_CAP; main-v4 and main-v6 have their
            # own wider ones (12 and 14), which is what carries those tables
            # to 210 and 300 - the first turn is the only cap that binds the
            # AppWorld pool.
            first_cap = {"main-v4": self.module.MAIN_V4_FIRST_TURN_CAP,
                         "smoke-v4": self.module.MAIN_V4_FIRST_TURN_CAP,
                         "main-v6": self.module.MAIN_V6_FIRST_TURN_CAP,
                         "smoke-v6": self.module.MAIN_V6_FIRST_TURN_CAP,
                         }.get(name, self.module.FIRST_TURN_CAP)
            for case in items:
                if case["source_dataset"] == "lab":
                    continue
                steps = [len(t["steps"]) for t in tasks[case["task_id"]]["gold"]]
                self.assertLessEqual(max(steps), self.module.TURN_CAP, case["case_id"])
                self.assertLessEqual(steps[0], first_cap, case["case_id"])

    def test_the_five_family_table_gives_every_store_the_same_count(self):
        """main-v4: a source task gives the combined case and one per store, so
        growing the table means more source tasks, not more families."""
        main = self.sets["main-v4"]
        self.assertEqual(len(main), 210)
        per_source = Counter((c["source_dataset"], c["source_task_id"]) for c in main)
        self.assertEqual(set(per_source.values()), {1 + len(self.module.MAIN_V4)})
        self.assertEqual(len(per_source), self.module.MAIN_V4_SOURCES * 3)
        per_dataset = Counter(d for d, _ in per_source)
        self.assertEqual(set(per_dataset.values()), {self.module.MAIN_V4_SOURCES})
        combo = [c for c in main if c["scenario"] == "combo"]
        self.assertEqual(len(combo), len(per_source))
        self.assertTrue(all(c["stores"] == self.module.COMBO_STORES for c in combo))
        single = Counter(c["stores"][0] for c in main if len(c["stores"]) == 1)
        self.assertEqual(set(single), set(self.module.MAIN_V4))
        self.assertEqual(set(single.values()), {self.module.MAIN_V4_SOURCES * 3})
        self.assertTrue(all(c["main"] for c in main))
        for store, families in self.module.MAIN_V4.items():
            for case in main:
                if case["stores"] == [store]:
                    self.assertIn(case["scenario"], families, case["case_id"])

    def test_the_five_family_smoke_suite_mirrors_it_from_the_dev_split(self):
        smoke = self.sets["smoke-v4"]
        self.assertEqual(len(smoke), self.module.SMOKE_V4_SOURCES * 3 * 5)
        self.assertEqual({c["split"] for c in smoke}, {"dev"})
        # Which family stands for M2 follows the source task, so the dev side
        # has its own mix; what must match is the stores it covers.
        allowed = {"combo", *(f for fs in self.module.MAIN_V4.values() for f in fs)}
        self.assertLessEqual({c["scenario"] for c in smoke}, allowed)
        single = Counter(c["stores"][0] for c in smoke if len(c["stores"]) == 1)
        self.assertEqual(set(single), set(self.module.MAIN_V4))
        self.assertEqual(set(single.values()), {self.module.SMOKE_V4_SOURCES * 3})
        self.assertEqual(sum(1 for c in smoke if c["scenario"] == "combo"),
                         self.module.SMOKE_V4_SOURCES * 3)
        key = lambda c: (c["source_dataset"], c["source_task_id"])  # noqa: E731
        self.assertEqual({key(c) for c in smoke}
                         & {key(c) for c in self.sets["main-v4"]}, set())

    def test_the_rsi_and_ablation_sets_have_the_sizes_the_docs_claim(self):
        self.assertEqual(len(self.sets["rsi"]), 60)
        self.assertEqual(len(self.sets["ablation"]), 96)
        self.assertEqual(len(self.sets["rsi-smoke"]), 9)
        self.assertEqual(len(self.sets["ablation-smoke"]), 24)
        self.assertEqual({c["scenario"] for c in self.sets["rsi"]}, set(self.module.RSI))
        self.assertEqual({c["scenario"] for c in self.sets["rsi-smoke"]},
                         set(self.module.RSI))
        self.assertLessEqual({c["scenario"] for c in self.sets["ablation"]},
                             {f for fs in self.module.ABLATION.values() for f in fs})
        # Each RSI source task gives one case of each family.
        per_source = Counter((c["source_dataset"], c["source_task_id"])
                             for c in self.sets["rsi"])
        self.assertEqual(set(per_source.values()), {len(self.module.RSI)})
        self.assertEqual(len(per_source), self.module.RSI_SOURCES)

    def test_the_new_sets_sit_on_the_main_source_tasks_and_keep_the_split(self):
        key = lambda c: (c["source_dataset"], c["source_task_id"])  # noqa: E731
        main = {key(c) for c in self.sets["main"]}
        for name in ("rsi", "ablation"):
            self.assertLessEqual({key(c) for c in self.sets[name]}, main, name)
            self.assertEqual({c["split"] for c in self.sets[name]}, {"heldout"}, name)
        for name in ("rsi-smoke", "ablation-smoke"):
            self.assertEqual({c["split"] for c in self.sets[name]}, {"dev"}, name)
            self.assertEqual({key(c) for c in self.sets[name]} & main, set(), name)

    def test_the_ablation_set_covers_one_store_per_case(self):
        for case in self.sets["ablation"] + self.sets["ablation-smoke"]:
            self.assertEqual(len(case["stores"]), 1, case["case_id"])
            self.assertIn(case["stores"][0], self.module.ABLATION, case["case_id"])
        per_store = Counter((c["source_dataset"], c["stores"][0])
                            for c in self.sets["ablation"])
        self.assertTrue(all(n <= self.module.ABLATION_SOURCES for n in per_store.values()))
        # Every ablated store is covered on every dataset, M3 included: without
        # the gain_tasks family no set starts a second task of one session.
        self.assertEqual(set(per_store), {(d, s) for d in self.module.DATASETS
                                          for s in self.module.ABLATION})

    def test_the_m3_family_starts_a_second_task_of_one_session(self):
        from exp_core.lab.harness import load_tasks
        tasks = load_tasks()
        cases = [c for c in self.sets["ablation"] if c["stores"] == ["M3"]]
        self.assertTrue(cases)
        for case in cases:
            task = tasks[case["task_id"]]
            # More than one task, and each later one opens by signing in again.
            self.assertGreater(len(set(task["tasks"])), 1, case["case_id"])
            for turn, which in enumerate(task["tasks"]):
                if turn and which != task["tasks"][turn - 1]:
                    # It signs in again, as a first turn does; in AppWorld the
                    # sign-in follows that benchmark's own opening reads.
                    opening = [call["name"] for step in task["gold"][turn]["steps"]
                               for call in step]
                    self.assertIn("auth_login", opening, case["case_id"])

    def test_the_balanced_main_set_gives_every_store_the_same_cases(self):
        """main-v2: one case of every store on every source task (2026-12-09)."""
        stores = list(self.module.MAIN_V2)
        for name, split, cap in (("main-v2", "heldout", self.module.MAIN_V2_SOURCES),
                                 ("smoke-v2", "dev", self.module.SMOKE_V2_SOURCES)):
            items = self.sets[name]
            self.assertEqual({c["split"] for c in items}, {split}, name)
            # One case per store per source task, no more.
            per_source = Counter((c["source_dataset"], c["source_task_id"],
                                  c["stores"][0]) for c in items)
            self.assertEqual(set(per_source.values()), {1}, name)
            # Every dataset covers every store the same number of times.
            per_store = Counter((c["source_dataset"], c["stores"][0]) for c in items)
            self.assertEqual(set(per_store),
                             {(d, s) for d in self.module.DATASETS for s in stores}, name)
            self.assertEqual(len(set(per_store.values())), 1, name)
            self.assertLessEqual(max(per_store.values()), cap, name)
            for case in items:
                self.assertEqual(len(case["stores"]), 1, case["case_id"])
                self.assertIn(case["scenario"],
                              self.module.MAIN_V2[case["stores"][0]], case["case_id"])
                self.assertTrue(case["main"], case["case_id"])
            # The prefix is balanced over the datasets and the stores alike.
            prefix = items[:len(stores) * len(self.module.DATASETS)]
            self.assertEqual(Counter(c["source_dataset"] for c in prefix),
                             {d: len(stores) for d in self.module.DATASETS}, name)
            self.assertEqual(Counter(c["stores"][0] for c in prefix),
                             {s: len(self.module.DATASETS) for s in stores}, name)

    def test_the_combined_set_puts_all_four_stores_on_every_case(self):
        """main-v3 (2026-12-09): every case is a ``combo`` case, so an ablation
        that switches one store off is a paired comparison on the main table
        itself. The tuning set is dev only and shares no source task with the
        main table, which is heldout."""
        for name, split, cap in (("main-v3", "heldout", self.module.MAIN_V3_SOURCES),
                                 ("smoke-v3", "dev", self.module.SMOKE_V3_SOURCES),
                                 ("tune-v3", "dev", self.module.TUNE_V3_SOURCES)):
            items = self.sets[name]
            self.assertTrue(items, name)
            self.assertEqual({c["split"] for c in items}, {split}, name)
            self.assertEqual({c["scenario"] for c in items}, {"combo"}, name)
            for case in items:
                self.assertEqual(case["stores"], self.module.COMBO_STORES, case["case_id"])
                self.assertTrue(case["main"], case["case_id"])
            # One case per source task.
            per_source = Counter((c["source_dataset"], c["source_task_id"]) for c in items)
            self.assertEqual(set(per_source.values()), {1}, name)
            per_dataset = Counter(c["source_dataset"] for c in items)
            self.assertLessEqual(max(per_dataset.values()), cap, name)
            if name != "tune-v3":
                # The reported sets are balanced over the datasets; the tuning
                # set is not, so that one small dev pool cannot shrink the rest.
                self.assertEqual(len(set(per_dataset.values())), 1, name)
        key = lambda c: (c["source_dataset"], c["source_task_id"])  # noqa: E731
        held = {key(c) for c in self.sets["main-v3"]}
        for name in ("smoke-v3", "tune-v3"):
            self.assertEqual(held & {key(c) for c in self.sets[name]}, set(), name)
        for case in self.sets["main-v3"]:
            self.assertNotIn(case["source_task_id"],
                             self.module.TOUCHED[case["source_dataset"]])

    def test_the_balanced_main_set_keeps_the_split_and_the_freeze(self):
        key = lambda c: (c["source_dataset"], c["source_task_id"])  # noqa: E731
        held = {key(c) for c in self.sets["main-v2"]}
        self.assertEqual(held & {key(c) for c in self.sets["smoke-v2"]}, set())
        for case in self.sets["main-v2"]:
            self.assertNotIn(case["source_task_id"],
                             self.module.TOUCHED[case["source_dataset"]])

    def test_the_m4_family_asks_again_for_a_write_the_service_refused(self):
        """The repeats come from later agents and nothing is applied."""
        from exp_core.lab.harness import load_tasks
        tasks = load_tasks()
        cases = [c for c in self.sets["main-v2"] + self.sets["smoke-v2"]
                 if c["stores"] == ["M4"]]
        self.assertTrue(cases)
        for case in cases:
            self.assertEqual(case["scenario"], "refused_retry", case["case_id"])
            task = tasks[case["task_id"]]
            asked = [[(call["name"], json.dumps(call["arguments"], sort_keys=True))
                      for step in turn["steps"] for call in step]
                     for turn in task["gold"][-3:]]
            self.assertEqual(asked[0], asked[1], case["case_id"])
            self.assertEqual(asked[1], asked[2], case["case_id"])
            # Each repeat is a different agent, so none can see the refusal.
            self.assertEqual(len(set(task["agents"][-3:])), 3, case["case_id"])

    def test_a_prefix_is_balanced_across_datasets(self):
        main = self.sets["main"]
        first = [c["source_dataset"] for c in main][:36]
        self.assertEqual(Counter(first), {"appworld": 12, "bfcl": 12, "tau2": 12})
        for items in self.sets.values():
            self.assertEqual([c["order"] for c in items], list(range(len(items))))


if __name__ == "__main__":
    unittest.main()
