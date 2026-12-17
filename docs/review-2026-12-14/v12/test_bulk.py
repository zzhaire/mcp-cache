import unittest
from bulk import Batch, FIELDS, ONE, MANY, ALBUM, LIB, pages


def songs(*ids):
    return [dict(name=ONE, arguments=dict(song_id=i)) for i in ids]


def row(i):
    return {**dict.fromkeys(FIELDS, 1), "song_id": i, "album_id": 8}


def plan():
    b = Batch("both")
    b.restore(
        [dict(name=ALBUM, arguments={})], [[dict(album_id=8, song_ids=[1, 2, 3])]]
    )
    return b


class Tests(unittest.TestCase):
    def test_permutation(self):
        b = plan()
        calls = songs(9, 3, 1, 2)
        g = b.plan(calls)
        self.assertEqual([x["name"] for x in g], [ONE, MANY])
        self.assertEqual(
            b.restore(g, [row(9), [row(1), row(2), row(3)]]),
            (calls, [row(i) for i in (9, 3, 1, 2)], []),
        )

    def test_bad_bulk(self):
        for result in (
            [],
            [row(1), row(2)],
            [row(3), row(2), row(2)],
            [row(1), row(2), row(4)],
            [row(1), row(2), dict(row(3), album_id=4)],
            [row(1), row(2), {k: v for k, v in row(3).items() if k != "like_count"}],
            {"error": "unauthorized"},
        ):
            b = plan()
            calls = songs(9, 1, 2, 3)
            group = b.plan(calls)
            kept, observed, retry = b.restore(group, [row(9), result])
            self.assertEqual((kept, observed), (calls[:1], [row(9)]))
            self.assertEqual(retry, calls[1:])
            self.assertEqual(b.plan(retry), retry)

    def test_bypass(self):
        for calls in (
            songs(1, 2),
            songs(1, 2, 3, 1),
            songs(1, 7, 2, 3),
            songs(1, 2, 3) + [dict(name="auth_logout", arguments={})],
        ):
            self.assertEqual(plan().plan(calls), calls)
        b = plan()
        b.plan(songs(9))
        self.assertEqual(b.plan(songs(1, 2, 3)), songs(1, 2, 3))

    def test_pages(self):
        calls = [dict(name=LIB, arguments=dict(page_index=i)) for i in range(8)]
        self.assertIsNone(pages(calls[::-1]))
        self.assertIsNone(pages(calls[1:5]))
        self.assertIsNone(pages([calls[0], calls[2]]))
        self.assertIsNone(pages([dict(calls[0], **{"as": "saved"}), calls[1]]))
        b = Batch("both")
        group = b.plan(calls)
        data = [dict(playlist_id=i + 1, song_ids=[1]) for i in range(23)]
        self.assertEqual(
            b.restore(group, [data[:20], data[20:]]),
            (calls, [data[i : i + 5] for i in range(0, 40, 5)], []),
        )
        self.assertEqual(
            b.restore(b.plan(calls), [data[:20], {"error": "unauthorized"}]),
            ([], [], calls),
        )


if __name__ == "__main__":
    unittest.main()
