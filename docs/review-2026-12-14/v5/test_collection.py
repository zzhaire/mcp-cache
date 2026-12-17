import unittest

from collection_plan import PAGES, SONG, SEARCH, plan


class Collections(unittest.TestCase):
    def test_paging(self):
        calls = [dict(name=PAGES, arguments=dict(page_index=n)) for n in range(8, 12)]
        self.assertEqual(len(plan(calls, [])), 4)
        result = plan(calls, [], unordered=True)
        self.assertEqual(len(result), 1)
        self.assertEqual(
            result[0].call["arguments"], {"page_index": 2, "page_limit": 20}
        )
        self.assertIsNone(result[0].unpack({"error": "unauthorized"}))
        self.assertEqual(
            [len(p) for p in result[0].unpack([{"playlist_id": n} for n in range(13)])],
            [5, 5, 3, 0],
        )
        self.assertEqual(len(plan(calls[::-1], [], unordered=True)), 4)

    def test_partial_search_falls_back(self):
        calls = [dict(name=SONG, arguments=dict(song_id=n)) for n in [11, 12]]
        albums = [dict(song_ids=[11, 12], album_id=7)]
        self.assertEqual(len(plan(calls, albums, unordered=True)), 2)
        group = plan(calls, albums, unordered=True, search_available=True)[0]
        self.assertEqual(group.call["name"], SEARCH)
        self.assertIsNone(group.unpack([{"song_id": 11, "album_id": 7}]))
        self.assertIsNone(group.unpack([{"song_id": 11, "album_id": 7}] * 2))
        self.assertEqual(
            len(plan(calls * 2, albums, unordered=False, search_available=True)), 4
        )

    def test_preserve_order_around_actions(self):
        calls = [dict(name=PAGES, arguments=dict(page_index=n)) for n in range(4)]
        calls.append(dict(name="spotify__play_music", arguments={}))
        self.assertEqual([g.call for g in plan(calls, [], unordered=True)], calls)
