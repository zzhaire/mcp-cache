"""Regression checks for the opt-in local profile and decision receipts."""

import json
import unittest
from unittest.mock import Mock

from exp_core.scheduler import Scheduler
from exp_core.scheduler_policy import resolve
from exp_core.settings import CONFIGS
from ours.turn_reads import PROFILE, decision_note, profile_scope, disclose_public


class LocalReads(unittest.TestCase):
    def setUp(self):
        policy = json.loads((CONFIGS / "experiments/client-receipts.json").read_text())
        self.rt = Scheduler(resolve(policy["scheduler"]), clock=lambda: 0)
        self.meta = dict(
            app="supervisor",
            server="lab",
            tool=PROFILE,
            principal=None,
            fresh_class="static",
            reads=["supervisor/state"],
        )
        self.fetch = Mock(return_value={"first_name": "Sam"})

    def call(self, speaker="a", task=1, name=PROFILE, scope=None):
        return self.rt.call(
            name,
            {},
            self.fetch,
            readonly=True,
            meta=self.meta,
            scope=profile_scope("run", task, speaker) if scope is None else scope,
        )

    def test_isolation_and_no_publication(self):
        self.call()
        self.call()
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(self.rt.stats["M2_hits"], 1)
        self.assertEqual(list(self.rt.iter_valid_reads()), [])
        self.call(speaker="b")
        self.call(task=2)
        self.call(scope="run")
        self.assertEqual(self.fetch.call_count, 4)

    def test_secret_fields_are_not_cached(self):
        for field in ("password", "access_token", "session", "other"):
            self.fetch.return_value = {field: "fixture"}
            self.call()
            self.call()
        self.assertEqual(self.fetch.call_count, 8)

    def test_other_server_or_mutable_data_never_eligible(self):
        base = self.meta
        for item in (
            {"server": "remote"},
            {"principal": "user"},
            {"fresh_class": "slow"},
            {"reads": []},
        ):
            self.meta = {**base, **item}
            self.call()
            self.call()
        self.assertEqual(self.fetch.call_count, 8)

    def test_revoke_still_invalidates(self):
        self.call()
        self.rt.invalidate_authorization()
        self.call()
        self.assertEqual(self.fetch.call_count, 2)

    def test_only_related_public_collection(self):
        tools = [{"name": "ref_get_rate"}, {"name": "ref_list_currencies"}]
        history = {1: {"name": "ref_get_rate"}, 2: {"name": "bank_get_balance"}}
        for q in ("All my accounts", "Every currency", "Latest balance"):
            self.assertEqual(disclose_public(q, history, tools), history)
        altered = disclose_public(
            "Give the rate of every currency in the list", history, tools
        )
        self.assertTrue(altered[1]["asked_with"])
        self.assertEqual(altered[2], history[2])
        self.assertNotIn("asked_with", history[1])

    def test_receipt_is_never_authorization(self):
        self.assertEqual(decision_note(1, 0), "")
        self.assertIn("fresh observations", decision_note(0, 0))
        self.assertIn("read again", decision_note(1, 3))
