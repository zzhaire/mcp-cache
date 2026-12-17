"""Exercise safety boundaries on the existing Lab implementation, not on inferred scores."""

import unittest
from collections import Counter
from adaptive25 import Router, Session, ITEM, LIST, ACCOUNTS, BAL
from twin25 import execute, trace, flatten
from rotate25 import make
from stress25 import fixture
from types import SimpleNamespace


class Cases(unittest.TestCase):
    def test_ambiguity(self):
        with self.assertRaises(ValueError):
            Router("read", set(), "unknown", Counter(), Session())

    def test_never_drop_balances(self):
        for mode in [
            "pilot",
            "survey",
            "adjacent",
            "diverse",
            "isolate",
            "strict",
            "fenced",
        ]:
            t = make("quiet", 29500)
            _, result = execute(t, mode)
            expected = [
                c["arguments"]
                for g in t["gold"]
                for b in g["steps"]
                for c in b
                if c["name"] == BAL
            ]
            self.assertEqual(
                expected,
                [c["arguments"] for _, c in flatten(result) if c["name"] == BAL],
            )

    def test_equal_visible_histories(self):
        original = make("quiet", 29500)
        moved = make("bank", 29500)
        self.assertEqual(original["turns"], moved["turns"])

        def run(t, m):
            return execute(t, m)[1]

        a, b = (run(t, "diverse") for t in [original, moved])
        self.assertEqual(trace(flatten(a)), trace(flatten(b)))
        self.assertTrue(a["oracle"]["success"])
        self.assertFalse(b["oracle"]["success"])
        c = run(moved, "fenced")
        self.assertTrue(c["oracle"]["success"])
        self.assertNotEqual(c["answers"], b["answers"])

    def test_no_reuse_on_revocation_or_explicit_repeat(self):
        for key in ("revoke", "deposit", "encoding", "between"):
            _, r = execute(fixture(key, 25100), "fenced")
            self.assertTrue(r["oracle"]["success"])
        s = Session()
        q = "Please check the category of the shop items named Desk and Pen again."
        self.assertTrue(Router(q, {ITEM, LIST}, "diverse", Counter(), s).audit)

    def test_mismatch_restores_directory(self):
        r = Router("read", {ITEM, LIST}, "pilot", Counter(), Session())
        a = SimpleNamespace(
            runtime=SimpleNamespace(auth_epoch=1, refreshers={}, _authorized_until={}),
            tokens={},
            lab_contract={},
            scope="s",
            subject_of=lambda n: None,
            scope_for=lambda n: "s",
        )
        r.expect_shop = ["sku-other"]
        calls = [{"name": ITEM, "arguments": {"sku": "sku-pen"}, "as": "pen"}]
        restore = r.before(calls, a)
        self.assertEqual(restore, [{"name": LIST, "arguments": {}}])
        _, _, retry = r.after(restore, [[]])
        self.assertEqual(retry, calls)
        self.assertEqual(r.derivations, {})
        self.assertEqual(r.before(calls, a), calls)


if __name__ == "__main__":
    unittest.main()
