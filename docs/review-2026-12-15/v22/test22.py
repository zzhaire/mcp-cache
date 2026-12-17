"""Unit checks for per-decision binding without any external service."""

import unittest
from collections import Counter
from engine22 import Stage, Roster
from sequence22 import Sequence
from bind22 import VerifyTwice
from top21 import PLAY, ONE, MANY, LIB, call


class TestPlans(unittest.TestCase):
    def setUp(self):
        self.q = "Play the most listened to song on Spotify from my Example playlist."
        self.tools = {LIB, ONE, MANY, PLAY}
        self.a = object()
        self.ids = [11, 12, 13]
        self.actions = [call(PLAY, song_id=11)]
        self.rows = [dict(song_id=i, play_count=i) for i in self.ids]

    def staged(self):
        p = Sequence(self.q, self.tools, Counter())
        p.match = {9}
        p.target = set(self.ids)
        reads = [call(ONE, song_id=i) for i in self.ids]
        self.assertEqual(p.before(reads[:2], self.a), [])
        self.assertEqual(p.before(reads[2:], self.a), [])
        ops = p.before(self.actions, self.a)
        return p, ops, p.bind(ops, self.a)

    def test_dispatch(self):
        p, ops, b = self.staged()
        for c, r in zip(list(ops), self.rows):
            b.feed(object(), ONE, c["arguments"], r)
            self.assertEqual(len(b.work), 3)
            b.feed(self.a, ONE, c["arguments"], r)
        self.assertEqual(b.work[-1], call(PLAY, song_id=13))
        self.assertEqual(ops, b.work)
        self.assertEqual(p.after(ops, self.rows + [{}])[2], [])
        self.assertEqual(self.actions[0]["arguments"]["song_id"], 11)

    def test_refuse(self):
        for bad in [{"error": "unauthorized"}, {"song_id": 14, "play_count": 15}]:
            p, ops, b = self.staged()
            for c, r in zip(ops, [bad] + self.rows[1:]):
                b.feed(self.a, ONE, c["arguments"], r)
            self.assertEqual(len(b.work), 3)

    def test_alias(self):
        p = Sequence(self.q, self.tools, Counter())
        p.match = {9}
        p.target = set(self.ids)
        op = call(ONE, song_id=11)
        op["as"] = "needed"
        self.assertEqual(p.before([op], self.a), [op])

    def test_conflict(self):
        p = VerifyTwice(self.q, self.tools, Counter())
        p.target = set(self.ids)
        p.width = 1
        page = self.rows[::-1]
        self.assertEqual(p.prove([page, page]), 13)
        self.assertIsNone(p.prove([page, page[1:]]))
        self.assertIsNone(p.prove([page, page[::-1]]))

    def test_directory(self):
        for mode in ("retained", "dual"):
            q = "Tell me the category of the shop items named Pen and Lamp."
            calls = [call("shop_list_items")]
            stage = Stage(
                q, {"shop_list_items", "shop_get_item"}, mode, Counter(), Roster()
            )
            self.assertEqual(stage.before(calls, None), calls)


if __name__ == "__main__":
    unittest.main()
