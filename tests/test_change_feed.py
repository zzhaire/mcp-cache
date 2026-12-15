"""Change delivery at real lab boundaries and scoped invalidation on the host."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from exp_core import runner
from exp_core.lab.change_feed import ChangeFeed, Publisher
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent
from exp_core.lab.world import TOOLS
from exp_core.scheduler import Scheduler
from exp_core.scheduler_policy import resolve
from exp_core.settings import CONFIGS


def policy():
    return json.loads((CONFIGS / "experiments/validated-reuse.json").read_text())


@unittest.skipUnless(os.name == "posix", "lab pipe needs POSIX")
class FeedTests(unittest.TestCase):
    def setUp(self):
        self.runtime = Scheduler(resolve(policy()["scheduler"]), clock=lambda: 0)
        self.feed = ChangeFeed()
        self.feed.fd, self.writer = os.pipe()
        self.addCleanup(self.feed.close)
        os.set_blocking(self.feed.fd, False)
        self.publisher = Publisher(self.writer)
        self.tokens = {"bank": "b", "shop": "s"}
        for app, token in self.tokens.items():
            self.runtime.save_credential("svc", app, [], token, 3600, principal=app)

    def tearDown(self):
        if self.writer is not None:
            os.close(self.writer)

    def drain(self):
        self.feed.drain(self.runtime, self.tokens)

    def read(self, tool, **arguments):
        spec = TOOLS[tool]
        self.publisher.track(spec, arguments)
        meta = {"server": "lab", "app": spec["app"], "principal": spec["app"],
                "fresh_class": spec["fresh_class"],
                "reads": [r.format(**arguments) for r in spec["reads"]]}
        return self.runtime.call(tool, arguments, lambda: arguments,
                                 readonly=True, scope="lab", meta=meta)

    def visible(self):
        return [v for _, v in self.runtime.iter_valid_reads()]

    def test_change_is_scoped_and_rearms_on_new_read(self):
        self.read("bank_get_balance", account="checking")
        self.read("bank_list_transfers", account="checking")
        self.read("bank_get_balance", account="savings")
        self.publisher("resources", "bank/balance/unseen")
        self.drain()
        self.assertEqual(self.feed.size, 0)
        self.publisher("resources", "bank/balance/checking", "bank/transfers/checking")
        self.drain()
        self.assertEqual(self.visible(), [{"account": "savings"}])
        self.read("bank_get_balance", account="savings")
        self.assertEqual(self.runtime.stats["M2_hits"], 1)
        self.read("bank_get_balance", account="checking")
        self.publisher("resources", "bank/balance/checking")
        self.drain()
        self.assertEqual(self.feed.sequence, 2)
        self.assertEqual(self.visible(), [{"account": "savings"}])

    def test_revocation_removes_static_references_only_for_that_app(self):
        self.read("shop_get_item", sku="sku-lamp")
        self.read("bank_get_balance", account="checking")
        self.publisher("revoke", "shop")
        self.drain()
        self.assertEqual(self.visible(), [{"account": "checking"}])
        self.assertEqual(self.tokens, {"bank": "b"})
        self.assertIsNone(self.runtime.credential("svc", "shop", [], principal="shop"))
        self.assertEqual(self.runtime.credential("svc", "bank", [], principal="bank"), "b")

    def test_unknown_dependency_flushes_data_but_keeps_session(self):
        self.read("bank_get_balance", account="checking")
        self.publisher.track(TOOLS["bank_get_balance"], {})
        self.publisher("resources", "bank/balance/other")
        self.drain()
        self.assertEqual(self.visible(), [])
        self.assertEqual(self.runtime.credential("svc", "bank", [], principal="bank"), "b")

    def test_directory_only_keeps_results_and_continues_tracking(self):
        self.read("bank_get_balance", account="checking")
        self.publisher("directory")
        self.drain()
        self.assertIn("lab", self.runtime.catalog_dirty)
        self.assertEqual(self.visible(), [{"account": "checking"}])
        self.publisher("resources", "bank/balance/checking")
        self.drain()
        self.assertEqual(self.visible(), [])

    def test_catalog_behavior_change_and_revoke_in_one_boundary(self):
        self.read("shop_get_item", sku="sku-lamp")
        self.publisher("catalog")
        self.publisher("revoke", "bank")
        self.drain()
        self.assertIn("lab", self.runtime.catalog_dirty)
        self.assertEqual(self.visible(), [])
        self.assertEqual(self.tokens, {"shop": "s"})

    def test_gap_or_disconnect_is_fatal(self):
        os.write(self.writer, b'[2,"reset",[]]\n')
        with self.assertRaisesRegex(RuntimeError, "sequence"):
            self.drain()
        os.close(self.writer)
        self.writer = None
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            self.drain()

    def test_partial_and_unknown_frames_are_fatal(self):
        os.write(self.writer, b'[1,"reset",[]]')
        with self.assertRaisesRegex(RuntimeError, "truncated"):
            self.drain()
        os.write(self.writer, b'[1,"unknown",[]]\n')
        with self.assertRaisesRegex(RuntimeError, "invalid change"):
            self.drain()


@unittest.skipUnless(os.name == "posix", "lab pipe needs POSIX")
class ThroughHost(unittest.TestCase):
    def replay(self, task, candidate=True, audit=True):
        with tempfile.TemporaryDirectory() as d, patch("builtins.print"), patch.object(
                runner, "generate", scripted_agent(task)):
            row = runner.run_task("lab", task["id"], "scripted-reference", "ours",
                                  Path(d), case_split="diagnostic", max_steps=64,
                                  policy=policy() if candidate else {"scheduler": "unified_team"},
                                  lab_options={"audit": audit})
        self.assertEqual(row["status"], "completed", row.get("error"))
        return row

    def test_missing_dependencies_are_rejected_before_startup(self):
        with tempfile.TemporaryDirectory() as d, patch.object(runner.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(ValueError, "full contract"):
                runner.run_task("lab", "lab-repeat-read", "scripted-reference", "ours",
                                Path(d), case_split="diagnostic", policy=policy(),
                                lab_options={"contract": "wrong"})
            launch.assert_not_called()

    def test_audit_does_not_drive_invalidation(self):
        task = load_tasks()["time-midturn-contract-drift"]
        observed = self.replay(task)
        blind = self.replay(task, audit=False)
        self.assertTrue(observed["task_success"])
        self.assertEqual(observed["delivery"]["stale"], [])
        self.assertEqual(observed["change_notifications"], 1)
        for k in ("mcp_requests", "change_bytes", "change_notifications", "turn_answers"):
            self.assertEqual(observed[k], blind[k])

    def test_stable_read_storm_preserves_requests_hits_and_publication(self):
        self.assertNotIn("change_feed", resolve("unified_team")["invalidation"])
        task = load_tasks()["m2-read-storm"]
        old = self.replay(task, candidate=False)
        new = self.replay(task)
        self.assertNotIn("change_notifications", old)
        self.assertEqual(new["change_notifications"], 0)
        for key in ("task_success", "mcp_requests", "mcp_requests_catalog", "prefetch_requests",
                    "publish_results_count", "turn_answers"):
            self.assertEqual(old[key], new[key])
        self.assertGreater(new["runtime"]["M2_hits"], 0)
        self.assertEqual(old["runtime"]["M2_hits"], new["runtime"]["M2_hits"])
