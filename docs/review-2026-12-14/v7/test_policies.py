import unittest
from policies import BAL, Window


class WindowTests(unittest.TestCase):
    def setUp(self):
        w = self.w = Window("first")
        w.begin(0)
        for k in "abc":
            w.observe(k, 0, 0)
        w.begin(1)
        self.calls = [dict(name=BAL, arguments=dict(account=k)) for k in "abc"]

    def test_guard(self):
        w = self.w
        self.assertTrue(w.eligible_batch("Summary", self.calls))
        self.assertFalse(w.eligible_batch("Check again", self.calls))
        self.assertFalse(w.eligible_batch("Summary", self.calls[:1]))
        self.assertFalse(w.eligible_batch("Summary", self.calls * 2))
        self.assertIsNone(w.take("a", 1))
        w.observe("a", 0, 1)
        self.assertEqual(w.take("b", 1), 0)
        self.assertIsNone(w.take("b", 1))
        self.assertIsNone(w.take("c", 181))

    def test_tail(self):
        w = self.w
        w.arm = "tail"
        self.assertTrue(w.eligible_batch("Summary", self.calls))
        w.observe("a", 0, 1)
        self.assertIsNone(w.take("b", 1))
        w.observe("b", 0, 1)
        self.assertEqual(w.take("c", 1), 0)
        w.begin(2)
        w.observe("a", 0, 2)
        w.observe("b", 0, 2)
        self.assertIsNone(w.take("c", 2))

    def test_invalidation(self):
        w = self.w
        w.observe("a", 1, 1)
        self.assertNotIn("b", w.items)
        w.observe("b", 0, 1)
        w.begin(2)
        w.observe("a", 1, 2)
        self.assertIsNone(w.take("b", 2))
        w.barrier()
        self.assertFalse(w.items)
        self.assertTrue(w.block)


if __name__ == "__main__":
    unittest.main()
