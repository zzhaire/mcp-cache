"""Faults and boundaries specific to the co-located revision candidate."""

import json
import os
import unittest
from unittest.mock import Mock, patch
from exp_core.lab.harness import build_runtime
from exp_core.lab.revision import RevisionFeed, RevisionPublisher, HEADER, LIMIT
from exp_core.lab.world import TOOLS
from exp_core.runner import resolve_policy
from exp_core.scheduler import Scheduler
from exp_core.scheduler_policy import resolve


@unittest.skipUnless(os.name == "posix", "POSIX co-located extension")
class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.feed = RevisionFeed()
        self.addCleanup(self.feed.close)
        self.feed.subscribed = True
        self.pub = RevisionPublisher(self.feed.fd)
        self.runtime = Scheduler(resolve("unified_team"), clock=lambda: 0)
        self.tokens = {"bank": "b", "shop": "s"}
        self.access = Mock()
        self.access.subject_of.return_value = "bank+alice"
        self.meta = {
            "server": "lab",
            "app": "bank",
            "principal": "bank",
            "fresh_class": "slow",
            "reads": ["bank/balance/a"],
        }
        self.key = json.dumps(["lab", "bank_get_balance", {"account": "a"}])
        for app, token in self.tokens.items():
            self.runtime.save_credential("service", app, [], token, 3600, principal=app)
        self.read()

    def read(self):
        self.pub.track(TOOLS["bank_get_balance"], {"account": "a"})
        self.runtime.call(
            "bank_get_balance",
            {"account": "a"},
            lambda: 500,
            scope="lab",
            readonly=True,
            meta=self.meta,
        )
        self.feed.audience("A", 0).remember(
            self.key, "bank_get_balance", "bank+alice", self.meta, 0, 1
        )

    def commit(self):
        self.pub.commit()
        self.feed.drain(self.runtime, self.tokens)

    def notice(self, speaker="A", published=()):
        return self.feed.audience(speaker, 0).notice(self.access, 0, published, {"lab"})

    def test_last_payload_missing_no_later_notification(self):
        self.pub("revoke", "bank")
        self.pub.commit()
        os.pwrite(self.feed.fd, b"!", HEADER.size)
        self.feed.drain(self.runtime, self.tokens)
        self.assertFalse(self.tokens)
        self.assertFalse(list(self.runtime.iter_valid_reads()))
        self.assertEqual(self.feed.resets, 1)
        self.assertIn("lab", self.runtime.catalog_dirty)

    def test_gap_invalidates_all_including_static_and_credentials(self):
        self.pub("resources", "bank/balance/a")
        self.pub.commit()
        self.pub("directory")
        self.commit()
        self.assertEqual(self.feed.resets, 1)
        self.assertFalse(list(self.runtime.iter_valid_reads()))
        self.assertIsNone(
            self.runtime.credential("service", "shop", [], principal="shop")
        )

    def test_header_failure_stops(self):
        self.pub("directory")
        self.commit()
        os.pwrite(self.feed.fd, bytes(HEADER.size), 0)
        with self.assertRaisesRegex(RuntimeError, "revision header"):
            self.feed.drain(self.runtime, self.tokens)

    def test_incomplete_commit_cannot_return_success(self):
        self.pub("revoke", "shop")
        with (
            patch.object(os, "pwrite", return_value=0),
            self.assertRaises(RuntimeError),
        ):
            self.pub.commit()

    def test_coalesce_burst_preserves_revocation(self):
        for i in range(5000):
            self.pub("revoke", "shop")
            self.pub("directory")
        self.commit()
        self.assertEqual(self.feed.sequence, 1)
        self.assertEqual(self.tokens, {"bank": "b"})
        self.assertTrue(list(self.runtime.iter_valid_reads()))
        self.assertEqual(self.notice(), "")

    def test_oversize_falls_back_without_dropping_auth_or_overwriting_slot(self):
        for i in range(500):
            self.pub.track(TOOLS["bank_get_balance"], {"account": str(i)})
            self.pub("resources", "bank/balance/" + str(i))
        self.pub("revoke", "shop")
        self.commit()
        self.assertEqual(os.fstat(self.feed.fd).st_size, LIMIT + HEADER.size)
        self.assertEqual(self.tokens, {"bank": "b"})
        self.assertFalse(list(self.runtime.iter_valid_reads()))

    def test_speaker_and_subject_scoped_one_time_notice(self):
        self.pub("resources", "bank/balance/a")
        self.commit()
        self.assertEqual(self.notice("B"), "")
        text = self.notice()
        self.assertIn("bank_get_balance", text)
        for secret in ("alice", "500", "account"):
            self.assertNotIn(secret, text)
        self.assertEqual(self.notice(), "")
        self.read()
        self.pub("revoke", "bank")
        self.commit()
        self.access.subject_of.return_value = "bank+bob"
        self.assertEqual(self.notice(), "")

    def test_re_read_or_published_replacement_suppresses_reminder(self):
        self.pub("resources", "bank/balance/a")
        self.commit()
        self.read()
        self.assertEqual(self.notice(), "")
        self.pub("resources", "bank/balance/a")
        self.commit()
        self.assertEqual(self.notice(published={self.key}), "")

    def test_no_external_change_no_reminder(self):
        self.runtime.notify_data_changed("lab")
        self.commit()
        self.assertEqual(self.notice(), "")
        self.assertEqual(self.feed.sequence, 0)

    def test_in_process_replay_cannot_silently_claim_protection(self):
        policy = resolve_policy(
            "ours",
            {
                "scheduler": {
                    "base": "unified_team",
                    "overrides": {"invalidation": {"change_feed": "local_revision"}},
                }
            },
        )
        with self.assertRaisesRegex(ValueError, "live local lab"):
            build_runtime(policy)
