"""Guarded read paths and real host checks without any change notifications."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from exp_core import runner
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent
from exp_core.runtime import AccessFailure
from exp_core.scheduler import Scheduler
from exp_core.scheduler_policy import resolve
from exp_core.settings import CONFIGS
from ours.client_reuse import eligible_history


def candidate():
    return json.loads((CONFIGS / "experiments/client-reuse.json").read_text())


class ClientCache(unittest.TestCase):
    def setUp(self):
        self.policy = resolve(candidate()["scheduler"])
        self.runtime = Scheduler(self.policy, clock=lambda: 0)
        self.meta = dict(
            app="ref",
            server="lab",
            tool="ref_get_rate",
            principal=None,
            fresh_class="static",
            reads=["ref/rate/EUR"],
        )
        self.fetch = Mock(side_effect=[0.9, 1.1])

    def call(self, op="first"):
        return self.runtime.call(
            "ref_get_rate",
            {"currency": "EUR"},
            self.fetch,
            readonly=True,
            operation_id=op,
            scope="s",
            meta=self.meta,
        )

    def test_preserves_only_pinned_public_static_results(self):
        self.assertEqual([self.call(), self.call("second")], [0.9, 0.9])
        self.assertEqual(self.runtime.stats["M2_hits"], 1)
        self.assertEqual(len(list(self.runtime.iter_valid_reads())), 1)

    def test_static_requires_known_public_scope_server_and_dependencies(self):
        for change in (
            {"app": "other"},
            {"server": "foreign"},
            {"principal": "ref"},
            {"tool": "unknown"},
            {"fresh_class": "slow"},
            {"fresh_class": "volatile"},
            {"fresh_class": None},
            {"reads": []},
            {"fresh_class": "strict"},
        ):
            with self.subTest(change=change):
                runtime = Scheduler(self.policy, clock=lambda: 0)
                for n in (1, 2):
                    result = runtime.call(
                        "ref_get_rate",
                        {},
                        lambda: n,
                        readonly=True,
                        operation_id="same",
                        scope="s",
                        meta={**self.meta, **change},
                    )
                    self.assertEqual(result, n)
                self.assertEqual(list(runtime.iter_valid_reads()), [])

    def test_no_principal_field_means_unknown(self):
        del self.meta["principal"]
        self.assertEqual([self.call(), self.call()], [0.9, 1.1])

    def test_no_m4_fallback_for_denied_read(self):
        self.meta["principal"] = "ref"
        self.fetch.side_effect = [
            AccessFailure("business_error", outcome="not_executed"),
            2,
        ]
        with self.assertRaises(AccessFailure):
            self.call()
        self.assertEqual(self.call("second"), 2)
        self.assertEqual(self.runtime.stats["M4_failure_hits"], 0)

    def test_recheck_after_refusal_even_with_same_id(self):
        self.meta["principal"] = "ref"
        self.fetch.side_effect = [
            AccessFailure("business_error", outcome="not_executed"),
            2,
        ]
        with self.assertRaises(AccessFailure):
            self.call()
        self.assertEqual(self.call(), 2)
        self.assertEqual(self.fetch.call_count, 2)

    def test_client_mode_rejects_configured_server_cache(self):
        for key in ("server_cache_ttl", "server_list_cache_ttl"):
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(ValueError, "server cache"),
            ):
                runner.resolve_policy("ours", {**candidate(), key: 1})

    def test_write_recovery_is_not_disabled(self):
        write = Mock(return_value="ok")
        for _ in range(2):
            self.runtime.call(
                "update",
                {},
                write,
                operation_id="op",
                meta={"app": "ref", "server": "lab"},
            )
        self.assertEqual(write.call_count, 1)
        self.assertEqual(self.runtime.stats["M4_hits"], 1)

    def test_no_implicit_opt_in_or_feed(self):
        self.assertNotIn("client_only", resolve("unified_team")["ttl"])
        for source in ("local_revision", True):
            spec = candidate()["scheduler"]
            spec["overrides"]["invalidation"] = {"change_feed": source}
            with self.assertRaisesRegex(ValueError, "change feed"):
                resolve(spec)


class Prefetch(unittest.TestCase):
    def setUp(self):
        self.access = Mock()
        self.access.subject_of.return_value = "alice"
        self.access.lab_contract = {
            "bank_get_balance": dict(kind="read", fresh_class="slow", principal="bank")
        }
        self.record = dict(
            name="bank_get_balance",
            safe_preview=True,
            subject="alice",
            speaker="A",
            task=1,
            arguments={"account": "checking"},
        )

    def choose(self, text="What is my checking balance now?", step=0):
        return eligible_history(
            {"key": self.record},
            text,
            "precise",
            self.access,
            "A",
            1,
            step,
            [{"name": "bank_get_balance"}],
        )

    def test_intent(self):
        self.assertTrue(self.choose())
        for s in (
            "What was my checking balance?",
            "What are the latest checking transfers?",
            "What is the savings balance now?",
            "Don't check the checking balance again.",
            "Tell me my checking balance then recheck it.",
            "Now pay from checking balance.",
            "Never read the checking balance again.",
            "Show my previous checking balance now.",
        ):
            self.assertFalse(self.choose(s), s)
        self.assertFalse(self.choose(step=1))

    def test_no_cross_scope_preview(self):
        for k, v in (
            ("task", 2),
            ("speaker", "B"),
            ("subject", "bob"),
            ("safe_preview", False),
        ):
            with patch.dict(self.record, {k: v}):
                self.assertFalse(self.choose())
        self.access.lab_contract["bank_get_balance"]["fresh_class"] = "volatile"
        self.assertFalse(self.choose())


class Host(unittest.TestCase):
    def replay(self, audit, task_id, contract="full"):
        task = load_tasks()[task_id]
        fn = runner.MCP.tool

        def checked(client, name, arguments, control=False):
            self.assertNotIn(name, ("lab_list_and_subscribe", "lab_subscribe_changes"))
            if not audit and name == "invoke":
                self.assertFalse(arguments.get("shadow"))
            value = fn(client, name, arguments, control)
            if name in ("lab_note", "lab_advance"):
                value.pop("applied", None)
            return value

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("builtins.print"),
            patch.object(runner.MCP, "tool", checked),
            patch.object(runner, "generate", scripted_agent(task)),
        ):
            row = runner.run_task(
                "lab",
                task_id,
                "scripted",
                "ours",
                Path(folder),
                policy=candidate(),
                case_split="diagnostic",
                max_steps=64,
                lab_options={"audit": audit, "contract": contract},
            )
        self.assertEqual(row["status"], "completed", row.get("error"))
        self.assertNotIn("change_notifications", row)
        return row

    def test_audit_independent_and_live_preview(self):
        case = "lab-contract-drift"
        blind = self.replay(False, case)
        audited = self.replay(True, case)
        for k in (
            "mcp_requests",
            "turn_answers",
            "prefetch_requests",
            "publish_results_count",
        ):
            self.assertEqual(blind[k], audited[k])
        self.assertTrue(audited["task_success"])
        self.assertEqual(audited["delivery"]["stale"], [])
        self.assertEqual(audited["prefetch_requests"], 1)
        self.assertEqual(audited["runtime"]["M2_hits"], 0)

    def test_bad_write_dependency_and_incomplete_metadata(self):
        for level in ("wrong", "annotations"):
            row = self.replay(True, "m2-write-interleave", level)
            self.assertEqual(row["delivery"]["stale"], [])
            self.assertTrue(row["task_success"])
