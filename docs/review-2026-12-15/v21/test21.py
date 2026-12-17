"""Offline checks of intent restrictions, cover and sorted-result validation."""

import unittest
from itertools import combinations
from functools import lru_cache
from plan21 import intent, cover, ONE, window
from top21 import intersection


class Plans(unittest.TestCase):
    def test_order(self):
        for q in (
            "Check songs individually.",
            'Check in order. Tell me: the play count of each song in my Spotify playlist "A".',
            "Look through the first ten pages.",
        ):
            self.assertIsNone(intent(q))

    def test_live(self):
        self.assertEqual(
            intent("Play the most listened to song on Spotify from my Jazz playlist."),
            ("play", "Jazz"),
        )

    def test_rank(self):
        def query(keys):
            return intersection(
                [[dict(song_id=i, play_count=p) for i, p in keys]], {2, 3}
            )

        self.assertEqual(query([(1, 4), (2, 3), (3, 2)]), 2)
        self.assertIsNone(query([(2, 3), (3, 3), (1, 2)]))
        self.assertIsNone(query([(1, 3), (2, 4), (3, 1)]))
        self.assertIsNone(query([(2, 3), (2, 1)]))
        self.assertIsNone(query([(2, 3)]))
        self.assertIsNone(query([(1, 5), (4, 3)]))

    def test_cost(self):
        # Compare the DP with exhaustive contiguous partitions, not arbitrary API plans.
        for n in range(1, 9):
            for ids in combinations([1, 3, 16, 17, 20, 21, 29, 39, 46, 57], n):
                groups = cover(list(reversed(ids)), {})
                self.assertEqual(tuple(v for _, g in groups for v in g), ids)

                @lru_cache(None)
                def brute(i):
                    if i == len(ids):
                        return 0
                    return 1 + min(
                        brute(j)
                        for j in range(i + 1, len(ids) + 1)
                        if j == i + 1 or window(ids[i:j])
                    )

                self.assertEqual(len(groups), brute(0))

    def test_album(self):
        ids = [7, 42, 50]
        layout = cover(ids, {tuple(ids): 8})
        self.assertEqual(len(layout), 1)
        self.assertEqual(layout[0][0]["arguments"]["album_id"], 8)


if __name__ == "__main__":
    unittest.main()
