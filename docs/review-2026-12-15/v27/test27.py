"""Executable checks for the sampled optimization failures and the live fallback."""

from collections import Counter
from unittest.mock import patch
import unittest
from inspect import signature
import pressure24
from switch27 import fixture
from route27 import Plan, Memory, SOURCE, SECRET, BAL
from causal23 import flatten
from binding27 import binding
from exp_core.access import Access
from types import SimpleNamespace


def attempt(t, m):
    with (
        patch.object(pressure24, "Stage", Plan),
        patch.object(pressure24, "Roster", Memory),
    ):
        return pressure24.attempt(t, m)


class Tests(unittest.TestCase):
    def test_no_labels(self):
        self.assertEqual(
            list(signature(Plan).parameters),
            ["text", "tools", "mode", "stats", "roster"],
        )
        with self.assertRaises(ValueError):
            Plan("q", set(), "unknown", Counter(), Memory())

    def test_no_shift_in_live_path(self):
        t = fixture("pulse", 31001)
        ref, _ = attempt(t, "plain")
        changed, _ = attempt(t, "bracket")
        self.assertNotEqual(ref["answers"], changed["answers"])
        guarded, _ = attempt(t, "verified")
        self.assertEqual(ref["answers"], guarded["answers"])
        self.assertEqual(ref["requests"], guarded["requests"])

    def test_balance_remains_live(self):
        t = fixture("bank", 31002)
        actual = []
        for mode in ["plain", "fast", "confirm", "bracket", "shield", "verified"]:
            run, _ = attempt(t, mode)
            actual.append([c["arguments"] for _, c in flatten(run) if c["name"] == BAL])
        self.assertTrue(actual[0])
        self.assertTrue(all(x == actual[0] for x in actual))

    def test_missing_deposit(self):
        quiet, _ = attempt(fixture("quiet", 31001), "fast")
        moved, _ = attempt(fixture("bank", 31001), "fast")
        ref, _ = attempt(fixture("bank", 31001), "verified")
        self.assertEqual(quiet["answers"], moved["answers"])
        self.assertNotEqual(moved["answers"], ref["answers"])

    def test_middleware_is_local(self):
        original = Access._lab_meta
        stub = SimpleNamespace(dataset="lab", invoke_keyed=None)
        spec = dict(
            app="supervisor",
            kind="read",
            reads=["supervisor/state"],
            fresh_class="static",
        )
        with binding():
            self.assertEqual(
                Access._lab_meta(stub, SOURCE, {}, spec)["fresh_class"], "strict"
            )
            self.assertEqual(
                Access._lab_meta(stub, SECRET, {}, spec),
                original(stub, SECRET, {}, spec),
            )
        self.assertIs(Access._lab_meta, original)
        self.assertEqual(spec["fresh_class"], "static")

    def test_guard_does_not_drop_profile(self):
        q = "Tell me: my Venmo balance."
        a = SimpleNamespace(
            tokens={"venmo": True},
            runtime=SimpleNamespace(
                refreshers={"venmo": True},
                clock=lambda: 0,
                _authorized_until={"venmo": 10},
            ),
        )
        for n in [SOURCE, SECRET]:
            c = [dict(name=n, arguments={})]
            self.assertEqual(
                Plan(q, {n}, "shield", Counter(), Memory()).before(c, a), []
            )
            self.assertEqual(
                Plan(q, {n}, "verified", Counter(), Memory()).before(c, a), c
            )


if __name__ == "__main__":
    unittest.main()
