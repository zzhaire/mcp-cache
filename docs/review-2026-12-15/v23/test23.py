"""Local tests for comparison, scope, live binding, and the offline counterexample."""

from collections import Counter
from types import SimpleNamespace
import unittest
from copy import deepcopy
from physical23 import prove, rank, CrossCheck, Stage, call, ONE, PLAY, MANY
from runner22 import Roster
from top21 import LIB
from cover23 import fields, classify


class Tests(unittest.TestCase):
    def setUp(self):
        self.raw = [[dict(song_id=11, play_count=40), dict(song_id=12, play_count=39)]]
        self.head = deepcopy(self.raw[0])
        self.plan = CrossCheck(
            "Play the most listened to song on Spotify from my Example playlist.",
            {LIB, ONE, MANY, PLAY},
            Counter(),
        )
        self.plan.match = {2}
        self.plan.target = {11, 12}
        self.plan.played = {11: 40, 12: 39}
        self.a = SimpleNamespace(lab_contract={MANY: {"principal": None}})

    def test_disagree(self):
        self.assertEqual(prove(self.raw, [self.head, self.head], {11, 12}), 11)
        self.assertIsNone(prove(self.raw, [self.head, self.head[::-1]], {11, 12}))
        self.assertIsNone(prove(self.raw, [self.head], {11, 12}))
        self.assertIsNone(prove(self.raw, [self.head, self.head], {17}))
        self.head[-1]["play_count"] = 40
        self.assertIsNone(prove([self.head], [self.head, self.head], {11, 12}))

    def test_fallback(self):
        p = self.plan
        decide = [call(PLAY, song_id=11)]
        a = p.before(decide, self.a)
        b = p.after(a, self.raw)[-1]
        self.assertEqual(b, [rank(0), rank(0)])
        p.before(b, self.a)
        binding = p.bind(b, self.a)
        results = [self.head, self.head[::-1]]
        for c, x in zip(b, results):
            binding.feed(self.a, MANY, c["arguments"], x)
        self.assertNotIn(PLAY, [c["name"] for c in binding.work])
        points = p.after(b, results)[-1]
        self.assertEqual([c["name"] for c in points], [ONE, ONE])
        self.head[1]["play_count"] = 42
        replay = p.after(points, self.head)[-1]
        p.bind(replay, self.a)
        self.assertEqual(replay, [call(PLAY, song_id=12)])

    def test_incomplete(self):
        p = self.plan
        p.stage = "recover"
        p.played.clear()
        with self.assertRaises(RuntimeError):
            p.after([call(ONE, song_id=11)], self.head[:1])

    def test_field_names(self):
        self.assertEqual(fields("{p1[name]} {p10[price]}", "p1"), {"name"})
        self.assertIsNone(fields("{p1[items][0]}", "p1"))
        c = call("get_data_usage", customer_id="cx", line_id="la")
        d = call("get_details_by_id", id="la")
        x = dict(line_id="la", data_used_gb=1.3)
        self.assertEqual(
            classify(c, x, d, x, {"data_used_gb"}), "customer_link_missing"
        )
        self.assertIsNone(classify(c, x, d, dict(x, line_id="lb"), {"data_used_gb"}))

    def test_never_prune_unauthorized(self):
        text = "spotify remove song from playlist (playlist_id 5, song_id 8). Tell me whether it went through."
        plan = Stage(text, set(), "joint", Counter(), Roster())
        ops = [call("supervisor__show_profile")]
        self.assertEqual(plan.before(ops, None), ops)


if __name__ == "__main__":
    unittest.main()
