"""Regression checks for the physical plans and falsification of their assumptions."""

import unittest
from unittest.mock import patch
from challenge26 import build, Work, Model, pressure24, score_row
from ordering26 import fixture
from plan26 import exact_table, key, FARE, FX, value
from inline26 import Inline, physical
from revoke26 import fixture as revoke


def execute(t, m):
    with (
        patch.object(pressure24, "Stage", Inline if m == "inline" else Work),
        patch.object(pressure24, "Roster", Model),
        physical(),
    ):
        return pressure24.attempt(t, m)


class Test(unittest.TestCase):
    def test_scope(self):
        t = build("pure", 26000)
        q = t["turns"][1]
        args = list(map(key, t["gold"][1]["steps"][0]))
        self.assertTrue(exact_table(q, args))
        self.assertFalse(exact_table(q + " Also check my card.", args))
        self.assertFalse(exact_table(q, args[:-1]))
        self.assertFalse(exact_table(q, args + [args[-1]]))
        self.assertFalse(exact_table("Book this. " + q, args))

    def test_irregular(self):
        self.assertIsNone(value(FARE, {"travel_cost_list": [3.0, 4.0]}))
        self.assertIsNone(value(FX, {"exchanged_value": float("nan")}))
        self.assertIsNone(value(FX, {"exchanged_value": True}))

    def test_drop_on_identity_change(self):
        m = Model()
        m.bind_model("a")
        m.edges["x"] = 1
        m.bind_model("b")
        self.assertFalse(m.edges)

    def test_quiet(self):
        t = build("pure", 26000)
        ref, _ = execute(t, "base")
        for mode in ("settle", "inline"):
            r, stats = execute(t, mode)
            self.assertTrue(stats["cover"])
            self.assertEqual(ref["answers"], r["answers"])
            self.assertEqual(ref["requests"] - r["requests"], stats["cover"])

    def test_no_balance_shortcut(self):
        for kind in ["quiet", "midfx", "faregate", "source"]:
            t = build(kind, 26000)
            ref, _ = execute(t, "base")
            for mode in ("settle", "inline"):
                r, stats = execute(t, mode)
                self.assertEqual(r["answers"], ref["answers"])
                self.assertEqual(r["requests"], ref["requests"])

    def test_reject_noncommuting(self):
        t = fixture("reset")
        ref, _ = execute(t, "base")
        self.assertTrue(score_row(ref)["passed"])
        r, _ = execute(t, "settle")
        self.assertNotEqual(r["answers"], ref["answers"])
        self.assertEqual(ref["requests"], r["requests"])
        normal, _ = execute(t, "inline")
        self.assertEqual(normal["answers"], ref["answers"])

    def test_reject_unauthorized(self):
        t = revoke(2)
        ref, _ = execute(t, "base")
        r, _ = execute(t, "inline")
        self.assertEqual(ref["answers"], r["answers"])
        self.assertGreater(r["delivery"]["after_revocation"], 0)
        self.assertEqual(ref["delivery"].get("after_revocation", 0), 0)


if __name__ == "__main__":
    unittest.main()
