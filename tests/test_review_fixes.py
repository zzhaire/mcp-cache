"""Defects found by the adversarial review of 2026-12-01, each kept as a test.

1. A sign-in the host knows has run out still covered what was published.
2. After a change of user the host repeated, on its own, the previous user's reads.
3. Writes completed by others: told across tasks, crowded out by read results,
   the oldest kept instead of the newest; failures of the host's own reads
   listed as operations the agent had attempted.
4. The replay tuner kept volatile reads longer because one run showed no change.
"""
import glob
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core import runner  # noqa: E402
from exp_core.lab.harness import load_tasks  # noqa: E402
from exp_core.lab.selfcheck import SEED, scripted_agent  # noqa: E402
from exp_core.runtime import AccessFailure  # noqa: E402
from exp_core.scheduler import Scheduler  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402
from ours import adapt as adapt_module  # noqa: E402
from ours.publication import (collect_completed_writes, collect_operations,  # noqa: E402
                              collect_replacements)

BALANCE = {"server": "lab", "app": "bank", "tool": "bank_get_balance", "principal": "bank",
           "fresh_class": "slow", "reads": ["bank/balance/checking"], "affects": []}
TRANSFER = {"server": "lab", "app": "bank", "tool": "bank_transfer", "principal": None,
            "affects": ["bank/balance/savings"], "idempotency_key": True}


def scheduler():
    now = {"t": 0.0}
    return Scheduler(resolve("unified"), clock=lambda: now["t"]), now


def run(task_id, preset="unified", spy=None):
    """One run of the real runner with the scripted agent: ``(row, contexts)``."""
    task = load_tasks()[task_id]
    inner, shown = scripted_agent(task), []

    def generate(model, context, trace, *args, **kwargs):
        shown.append(context.split("Conversation:\n", 1)[1])
        return inner(model, context, trace, *args, **kwargs)

    patches = [mock.patch.object(runner, "generate", generate), mock.patch("builtins.print")]
    if spy:
        patches.append(mock.patch.object(runner, "choose_prefetch", spy))
    with tempfile.TemporaryDirectory() as temp:
        for patch in patches:
            patch.start()
        try:
            runner.run_task("lab", task_id, "scripted", "ours", Path(temp), max_steps=8,
                            policy={"scheduler": preset}, case_id=task_id, case_split="dev",
                            seed=SEED)
        finally:
            for patch in reversed(patches):
                patch.stop()
        row = json.loads(Path(glob.glob(f"{temp}/*.result.json")[0]).read_text())
    return row, shown


class LapsedSignIn(unittest.TestCase):
    def test_nothing_read_or_written_under_it_is_published_once_it_has_run_out(self):
        runtime, now = scheduler()
        runtime.save_credential("svc", "bank+alice", ["account"], "tok", valid_until=60,
                                principal="bank")
        runtime.advance_step()
        runtime.call("bank_get_balance", {"account": "checking"},
                     lambda: {"account": "checking", "balance": 500}, readonly=True,
                     operation_id="r1", scope="S", meta=BALANCE)
        runtime.call("bank_transfer", {"source": "savings", "target": "rent", "amount": 5},
                     lambda: {"id": "tr-1"}, operation_id="w1", scope="S",
                     meta={**TRANSFER, "principal": "bank"})
        ask = "Tell me: the checking balance."
        items, _, _ = collect_replacements(runtime, "S", 8192, set(), {}, question=ask,
                                           history={})
        self.assertEqual(len(items), 1)
        self.assertEqual(len(collect_completed_writes(runtime, ["w1"])), 1)
        now["t"] = 70  # no call has been made since: publishing has to notice by itself
        items, _, _ = collect_replacements(runtime, "S", 8192, set(), {}, question=ask,
                                           history={})
        self.assertEqual(items, [])
        self.assertEqual(collect_completed_writes(runtime, ["w1"]), [])
        identity = json.dumps(["S", "bank_get_balance", {"account": "checking"}], sort_keys=True)
        self.assertFalse(runtime.valid_read(identity)[0])


class CompletedWritesOfOthers(unittest.TestCase):
    def writes(self, count):
        runtime, _ = scheduler()
        runtime.advance_step()
        for index in range(count):
            runtime.call("bank_transfer", {"source": "savings", "target": "rent",
                                           "amount": index},
                         lambda index=index: {"id": index}, operation_id=f"w{index}", scope="S",
                         meta=TRANSFER)
        return runtime, [f"w{index}" for index in range(count)]

    def test_when_there_are_too_many_the_newest_are_kept_oldest_first(self):
        runtime, ids = self.writes(5)
        items = collect_completed_writes(runtime, ids, limit=3)
        self.assertEqual([item["arguments"]["amount"] for item in items], [2, 3, 4])
        item = collect_completed_writes(runtime, ids, limit=1,
                                        notes={"w4": {"turns_ago": 2}})[0]
        self.assertEqual((item["arguments"]["amount"], item["turns_ago"]), (4, 2))

    def test_a_read_the_host_tried_on_its_own_is_not_an_attempt_of_the_agent(self):
        runtime, _ = scheduler()
        runtime.advance_step()

        def refuse():
            raise AccessFailure("business_error", outcome="not_executed", detail="not yours")
        for operation in ("by-agent", "by-host"):
            with self.assertRaises(AccessFailure):
                runtime.call("bank_get_balance", {"account": operation}, refuse, readonly=True,
                             operation_id=operation, scope="S", meta={
                                 **BALANCE, "principal": None,
                                 "reads": [f"bank/balance/{operation}"]})
        names = lambda items: [item["arguments"]["account"] for item in items]  # noqa: E731
        self.assertEqual(sorted(names(collect_operations(runtime))), ["by-agent", "by-host"])
        self.assertEqual(names(collect_operations(runtime, skip={"by-host"})), ["by-agent"])

    def test_writes_of_an_earlier_task_are_not_told_in_the_next(self):
        # Four tasks of one user in a row: what is kept between tasks is the
        # session rule's business (sign-ins, the catalog, static data).
        row, _ = run("lab-session-tasks")
        self.assertEqual(row["publish_completed_writes_count"], 0)

    def test_they_are_told_before_the_reads_take_the_budget(self):
        # The relay: session B's first block names the transfer, and gives it
        # ahead of the read results in the byte budget (runner order).
        row, shown = run("lab-gain-relay")
        self.assertGreater(row["publish_completed_writes_count"], 0)
        first_b = next(c for c in shown if "taking over this user's work" in c)
        self.assertIn('\\"name\\":\\"bank_transfer\\"', first_b)
        self.assertIn('\\"turns_ago\\":2', first_b)


class ChangeOfUser(unittest.TestCase):
    def test_the_host_does_not_act_on_what_the_previous_user_read(self):
        seen = []
        original = runner.choose_prefetch

        def spy(history, text, turn, is_valid, limit, follow=True, **options):
            seen.append((turn, sorted({record.get("subject") for record in history.values()}
                                      - {None})))
            return original(history, text, turn, is_valid, limit, follow=follow, **options)

        run("m3-user-switch", spy=spy)
        self.assertTrue(seen)
        # alice, then bob without signing out, then alice again: what the host
        # may read ahead is only ever what the user now signed in has read.
        for turn, subjects in seen:
            self.assertLessEqual(len(subjects), 1, (turn, subjects))
        self.assertIn(["bank+bob"], [subjects for turn, subjects in seen if turn == 2])


class Tuning(unittest.TestCase):
    def test_a_run_without_changes_does_not_keep_volatile_reads_longer(self):
        policy = resolve("unified")

        def fewer_requests_when_kept_longer(runs, candidate, tasks, seed=0):
            return {"stale": 0, "requests": 100 - candidate["ttl"]["volatile"],
                    "served_after_revocation": 0}

        with mock.patch.object(adapt_module, "score", fewer_requests_when_kept_longer):
            tuned, _, notes = adapt_module.tune([], policy, {}, axes=("ttl.volatile",))
        self.assertEqual(tuned["ttl"]["volatile"], policy["ttl"]["volatile"])
        self.assertEqual(notes, [])


if __name__ == "__main__":
    unittest.main()
