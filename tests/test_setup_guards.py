"""The experiment setup, as fixed on 2026-12-10.

Each test here stands for one way the 12-09 runs were set up wrong. The
metrics did not change; what the setup now guarantees is that a number the
tables print can be attributed to the method:

* every profile asks for more than one repetition, because a change measured
  once cannot be told from the spread of its own arm;
* the step budget comes from the task's reference solution, not a flat cap;
* ``main-v5`` / ``smoke-v5`` give one case per source task, so the effective
  sample size is the case count;
* an ablation refuses arms that ran on different code versions.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

COMPARING_PROFILES = ("smoke", "smoke-v2", "smoke-v3", "smoke-v4", "smoke-v5",
                      "smoke-v6",
                      "full", "full-v2", "full-v3", "full-v4", "full-v5", "full-v6")


def config(name):
    return json.loads((ROOT / "configs" / f"{name}.json").read_text(encoding="utf-8"))


class Repeats(unittest.TestCase):
    def test_every_comparing_profile_asks_for_more_than_one(self):
        for name in COMPARING_PROFILES:
            with self.subTest(name):
                self.assertGreaterEqual(
                    config(name).get("repeats", 1), 3,
                    "one repetition cannot show its own spread")

    def test_the_cli_takes_the_number_from_the_config(self):
        """So it does not depend on whoever types the command."""
        from exp_core import cli
        parser = cli.profile_parser("smoke")
        self.assertIsNone(parser.parse_args([]).repeats,
                          "no default on the flag: the config decides")
        self.assertEqual(parser.parse_args(["--repeats", "5"]).repeats, 5)


class StepBudget(unittest.TestCase):
    def test_no_profile_carries_a_flat_cap(self):
        """exp_core/lab/budget.py: a flat per-turn cap is the wrong unit, and
        the paired comparison then measures the cap instead of the method.
        12-09 ran at a flat 16 and 30 of 168 runs were cut off."""
        for name in COMPARING_PROFILES:
            with self.subTest(name):
                self.assertEqual(config(name).get("max_steps"), "reference")


class IndependentObservations(unittest.TestCase):
    def setUp(self):
        self.sets = {name: json.loads(
            (ROOT / "data" / f"{name}-cases.json").read_text(encoding="utf-8"))["cases"]
            for name in ("main-v5", "smoke-v5")}

    def test_one_case_per_source_task(self):
        """n_eff is the number of source tasks, because cases built from one
        task share its world and its reference solution. In v2-v4 the four
        stores drew from the same ranked list, so 24 smoke cases stood on 6
        source tasks."""
        for name, cases in self.sets.items():
            with self.subTest(name):
                sources = [(c["source_dataset"], c["source_task_id"]) for c in cases]
                self.assertEqual(len(set(sources)), len(cases),
                                 "a source task may give only one case")

    def test_the_sets_are_not_empty_and_cover_every_store(self):
        for name, cases in self.sets.items():
            with self.subTest(name):
                self.assertGreater(len(cases), 10)
                self.assertEqual({c["stores"][0] for c in cases},
                                 {"M1", "M2", "M3", "M4"})

    def test_n_eff_beats_the_set_it_replaces(self):
        """Fewer cases, more independent observations -- the trade worth making."""
        def n_eff(name):
            cases = json.loads((ROOT / "data" / f"{name}-cases.json").read_text(
                encoding="utf-8"))["cases"]
            return len({(c["source_dataset"], c["source_task_id"]) for c in cases})
        self.assertGreater(n_eff("smoke-v5"), n_eff("smoke-v2"))
        self.assertGreater(n_eff("main-v5"), n_eff("main-v2"))

    def test_the_frozen_sets_still_pool_their_cases(self):
        """v2-v4 are left exactly as they were run, so their results stay
        reproducible; v5 is the sound set for what runs next."""
        cases = json.loads((ROOT / "data" / "smoke-v2-cases.json").read_text(
            encoding="utf-8"))["cases"]
        sources = {(c["source_dataset"], c["source_task_id"]) for c in cases}
        self.assertEqual((len(cases), len(sources)), (24, 6))


class ThreeCasesPerSourceTask(unittest.TestCase):
    """``main-v6`` (300 cases) trades cases per source task for source tasks.

    The interval is bootstrapped over source tasks, so cases built from one
    task count as one observation. ``main-v4`` gave a source task five cases
    and 300 of them would stand on 60 tasks; one AppWorld task's five variants
    were measured on 2026-12-10 to carry 4-5 points of the related-work token
    figure. ``main-v5``'s one case per task caps the table at ~115 from the
    frozen pool, so three is the most independent shape that reaches 300.
    """

    PER_SOURCE = 3

    def cases(self, name):
        return json.loads((ROOT / "data" / f"{name}-cases.json").read_text(
            encoding="utf-8"))["cases"]

    def test_a_source_task_gives_exactly_three_cases(self):
        for name in ("main-v6", "smoke-v6"):
            with self.subTest(name):
                counts = {}
                for case in self.cases(name):
                    key = (case["source_dataset"], case["source_task_id"])
                    counts[key] = counts.get(key, 0) + 1
                self.assertEqual(set(counts.values()), {self.PER_SOURCE},
                                 "every source task gives the same three cases")

    def test_no_case_asks_for_one_write_twice(self):
        """Our host holds back a repeat of a write the agent already made this
        turn (``recovery.repeat_write``), which a task that advances its state
        by repeating one write cannot survive: on AppWorld ``b119b1f_1``
        ("keep going to the previous song until ...") ``bare`` commits
        ``spotify__previous_song`` four times and passes, our host commits two
        (2026-12-10). Those cases measure the hold, not reuse, so the table
        leaves them out - and the selector decides that structurally, off the
        reference's own write log, not by naming the task.
        """
        from data.select_sets import repeats_a_write
        from exp_core.lab.harness import load_tasks

        tasks = load_tasks()
        for name in ("main-v6", "smoke-v6"):
            for case in self.cases(name):
                with self.subTest(case["case_id"]):
                    self.assertFalse(repeats_a_write(tasks[case["task_id"]]),
                                     "the reference commits one write twice")

    def test_n_eff_is_the_case_count_over_three(self):
        cases = self.cases("main-v6")
        sources = {(c["source_dataset"], c["source_task_id"]) for c in cases}
        self.assertEqual(len(cases), 300)
        self.assertEqual(len(sources), len(cases) // self.PER_SOURCE)

    def test_n_eff_beats_the_five_family_table_it_grows_from(self):
        """300 cases on 100 source tasks, against main-v4's 210 on 42.

        It does not beat ``main-v5``, which stands on 100 source tasks of its
        own: only 101 source tasks of the frozen pool can give three cases, so
        both sets sit at the pool's ceiling. What v6's 200 extra cases buy is
        three observations per cluster rather than one, and the noise that
        dominates a paired difference is per case (2026-12-10: the change in
        tokens tracks the change in rounds at R2 = 0.979), so averaging three
        cases of a source task cuts it while the task-level part stays.
        """
        def n_eff(name):
            return len({(c["source_dataset"], c["source_task_id"])
                        for c in self.cases(name)})
        self.assertGreater(n_eff("main-v6"), n_eff("main-v4"))
        self.assertGreaterEqual(n_eff("main-v6"), n_eff("main-v5"))
        self.assertEqual(len(self.cases("main-v6")),
                         self.PER_SOURCE * n_eff("main-v6"))

    def test_the_ablation_keeps_its_within_case_pairing(self):
        """A combo case puts all four stores to work in one conversation, so
        switching one off is paired on the same case. Most source tasks here
        have one; the table would still be sound without them, but the
        ablation would be back to comparing across cases."""
        cases = self.cases("main-v6")
        combo = [c for c in cases if c["scenario"] == "combo"]
        self.assertGreater(len(combo), len(cases) / 5)
        self.assertTrue(all(c["stores"] == ["M1", "M2", "M3", "M4"] for c in combo))

    def test_every_store_is_represented(self):
        for name in ("main-v6", "smoke-v6"):
            with self.subTest(name):
                stores = {s for c in self.cases(name) for s in c["stores"]}
                self.assertEqual(stores, {"M1", "M2", "M3", "M4"})


class M4SwitchesHaveInput(unittest.TestCase):
    """M4's switches are two groups and v2-v4 fed only one of them.

    ``recovery.failure_index`` / ``failure_ages`` / ``failure_ttl`` remember a
    refusal, and ``refused_retry`` exercises them. ``recovery.unknown_write`` /
    ``auth`` / ``repeat_write`` / ``breaker`` are the retry and idempotency
    switches, and nothing but ``transient`` and the four ``lost_*`` families
    ever gives them an input. v2-v4 mapped M4 to ``refused_retry`` alone, so on
    those sets ``M4_hits``, ``retries``, ``idempotent_retries`` and
    ``M4_repeat_holds`` were 0 in every case: a reading of those switches off
    that suite measured run-to-run noise, nothing else (2026-12-10).
    """

    MEMORY = {"refused_retry"}
    RETRY = {"transient", "lost_ack_keyed", "lost_ack_unkeyed",
             "lost_request_keyed", "lost_request_unkeyed"}

    def families(self, name):
        cases = json.loads((ROOT / "data" / f"{name}-cases.json").read_text(
            encoding="utf-8"))["cases"]
        return {c["scenario"] for c in cases if c["stores"] == ["M4"]}

    def test_both_groups_of_m4_switches_get_a_case(self):
        for name in ("main-v5", "smoke-v5", "main-v6"):
            with self.subTest(name):
                families = self.families(name)
                self.assertTrue(families & self.MEMORY,
                                "no case feeds failure_index/failure_ages/failure_ttl")
                self.assertTrue(families & self.RETRY,
                                "no case feeds unknown_write/auth/repeat_write/breaker")

    def test_the_main_table_covers_every_m4_family(self):
        """The main table decides what the paper may say about M4, so it carries
        all six: keyed and unkeyed differ in whether the contract declares an
        idempotency key, which is what picks idempotent_retry over
        reconcile_read."""
        for name in ("main-v5", "main-v6"):
            with self.subTest(name):
                self.assertEqual(self.families(name), self.MEMORY | self.RETRY)

    def test_the_retry_families_really_inject_a_fault(self):
        """A family in the set is not yet an input: the task has to carry the
        fault. ``refused_retry`` is the exception -- the world refuses a write
        that was already applied, so it needs no injected fault."""
        from exp_core.lab.harness import load_tasks
        tasks = load_tasks()
        cases = [case for name in ("main-v5", "main-v6")
                 for case in json.loads((ROOT / "data" / f"{name}-cases.json").read_text(
                     encoding="utf-8"))["cases"]]
        wanted = {"transient": "unavailable",
                  "lost_ack_keyed": "lost_ack", "lost_ack_unkeyed": "lost_ack",
                  "lost_request_keyed": "lost_request",
                  "lost_request_unkeyed": "lost_request"}
        seen = set()
        for case in cases:
            kind = wanted.get(case["scenario"])
            if kind is None:
                continue
            kinds = {f["kind"] for f in (tasks[case["task_id"]].get("faults") or [])}
            self.assertIn(kind, kinds, f'{case["case_id"]} injects {kinds or "nothing"}')
            seen.add(case["scenario"])
        self.assertEqual(seen, set(wanted), "a retry family has no case to check")


class AblationAttribution(unittest.TestCase):
    def test_arms_on_different_code_versions_are_refused(self):
        """An ablation says "switching this store off costs X"; if the host
        changed between the arms, whatever else changed is inside X. The 12-09
        v2 ablation ran that way and the table only footnoted it."""
        roots = ("results/smoke-v2-exp1", "results/smoke-v2-no-m1")
        if not all((ROOT / root).is_dir() for root in roots):
            self.skipTest("the 12-09 results are not in this checkout")
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts/ablation_table.py"), "--set", "smoke-v2",
             *(f"--arm={name}={root}" for name, root in zip(("ours", "no_m1"), roots))],
            cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0, "mixed code versions must be refused")
        self.assertIn("同一个代码版本", done.stderr + done.stdout)

    def test_the_refusal_can_be_waived_explicitly(self):
        from scripts import ablation_table
        parser = [a for a in dir(ablation_table) if a == "main"]
        self.assertTrue(parser, "ablation_table.main exists")
        source = (ROOT / "scripts/ablation_table.py").read_text(encoding="utf-8")
        self.assertIn("--allow-mixed-code", source)
        self.assertIn("allow_mixed_code", source)



class BaselineIsIdentifiable(unittest.TestCase):
    """Which baseline a saving was measured against must be recoverable.

    The sentence telling an arm not to repeat a read the conversation already
    shows is the difference between B0 and B0-P, i.e. the denominator of every
    saving. ``MCP_NO_REUSE_HINT=1`` flips its default from the environment, and
    until 12-10 neither the row nor the run-config hash carried it: the 12-09
    rows cannot now say which baseline they are.
    """

    def _plan(self, env):
        done = subprocess.run(
            [sys.executable, str(ROOT / "run"), "smoke", "--dry-run"],
            cwd=ROOT, capture_output=True, text=True, env={**os.environ, **env})
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return json.loads(done.stdout)

    def test_the_environment_moves_the_run_config_hash(self):
        plain = self._plan({})
        off = self._plan({"MCP_NO_REUSE_HINT": "1"})
        self.assertNotEqual(plain["run_config_sha256"], off["run_config_sha256"])

    def test_a_row_records_the_hint_it_ran_with(self):
        from exp_core import runner
        self.assertIn('row["reuse_hint"]',
                      (ROOT / "exp_core/runner.py").read_text(encoding="utf-8"))
        self.assertIsInstance(runner.REUSE_HINT_DEFAULT, bool)


class HandoffPackage(unittest.TestCase):
    """What ``scripts/handoff.py`` ships has to be what the run reads.

    The other machine gets the main table's suite from that script, not from
    git: ``data/recon-*-tasks.json`` is held out of the repository. If a case
    file is renamed and the script's list is not, the package silently goes out
    without it and the run over there is not the run over here.
    """

    @staticmethod
    def handoff():
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "handoff", ROOT / "scripts" / "handoff.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_package_lists_files_that_exist(self):
        handoff = self.handoff()
        for name in handoff.SUITE:
            with self.subTest(name):
                self.assertTrue((ROOT / name).is_file(), f"{name} 不在了")
        self.assertIn("data/main-v6-cases.json", handoff.SUITE)

    def test_the_package_pages_exist(self):
        """Each package ships one page; a missing one is a tar error in the
        middle of a 2 MB build, long after the useful moment."""
        module = self.handoff()
        for pages in (module.PAGES, module.PAGES_SMOKE):
            for arcname, source in pages:
                with self.subTest(page=arcname, source=source):
                    self.assertTrue((ROOT / source).is_file(), source)
            # Both kinds of package extract at the repository root and both
            # name their page HANDOFF.md, so whichever one someone unpacked is
            # the one they read.
            self.assertEqual({arcname for arcname, _ in pages}, {"HANDOFF.md"})
        self.assertNotEqual(module.PAGES, module.PAGES_SMOKE,
                            "冒烟和全量的说明不是同一页")
        # The archive extracts at the repository root, which has its own
        # README.md; a page named that would overwrite it.
        self.assertNotIn("README.md", [arcname for arcname, _ in module.PAGES])

    def test_a_smoke_package_offers_a_menu_of_models(self):
        """The model is part of run_config_sha256, so a package cannot pin one
        hash and still let the other machine choose. It carries every
        candidate's hash instead, and check --model picks the row -- which is
        what makes "you pick" and "I can verify it" both true at once."""
        module = self.handoff()
        self.assertEqual(module.SMOKE, ("smoke-v6", "smoke"))
        import inspect
        source = inspect.getsource(module.run_config)
        for needed in ("--model", "MCP_MODEL_BACKEND"):
            self.assertIn(needed, source, needed)
        # Every candidate names a backend this repository actually has; a typo
        # here ships a menu row that cannot be run.
        self.assertTrue(module.SMOKE_MODELS)
        for model, backend in module.SMOKE_MODELS:
            with self.subTest(model=model):
                self.assertIn(backend, ("claude", "codex", "traex"))
        keys = [module.menu_key(m, b) for m, b in module.SMOKE_MODELS]
        self.assertEqual(len(keys), len(set(keys)), "候选里有重复")

    def test_the_handoff_doc_points_at_configs_that_exist(self):
        """A command in the hand-off doc has to run on the other machine."""
        import re
        text = (ROOT / "docs" / "handoff-main-v6.md").read_text(encoding="utf-8")
        named = set(re.findall(r"configs/[\w.-]+\.json", text))
        self.assertIn("configs/full-v6.json", named)
        for name in sorted(named):
            # environment.local.json is per-machine and deliberately not in the
            # repository: the doc tells the other machine to write its own.
            if name.endswith("environment.local.json"):
                continue
            with self.subTest(name):
                self.assertTrue((ROOT / name).is_file(), f"{name} 不在了")

if __name__ == "__main__":
    unittest.main()
