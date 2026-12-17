from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time
from types import SimpleNamespace
import unittest

from flight28 import Flights, identity


class TestFlights(unittest.TestCase):
    def run_group(self, failure):
        arrived, release = Event(), Event()
        sent = []
        f = Flights()

        def fetch():
            sent.append(1)
            arrived.set()
            if not release.wait(5):
                raise TimeoutError()
            if failure:
                raise ValueError("unavailable")
            return {"rows": [1]}

        with ThreadPoolExecutor(max_workers=8) as pool:
            owner = pool.submit(f.execute, "op", fetch)
            try:
                self.assertTrue(arrived.wait(3))
                group = [owner] + [
                    pool.submit(f.execute, "op", fetch) for _ in range(7)
                ]
                limit = time.monotonic() + 3
                while f.joins < 7 and time.monotonic() < limit:
                    time.sleep(0.002)
                self.assertEqual(f.joins, 7)
                self.assertEqual(f.execute("new", lambda: 2), 2)
            finally:
                release.set()
            if failure:
                for job in group:
                    self.assertRaisesRegex(ValueError, "unavailable", job.result)
            else:
                replies = [job.result() for job in group]
                replies[0]["rows"].append(2)
                for v in replies[1:]:
                    self.assertEqual(v["rows"], [1])
        self.assertEqual(sent, [1])
        self.assertFalse(f.active)
        self.assertEqual(f.execute("op", lambda: 3), 3)

    def test_overlap(self):
        self.run_group(False)

    def test_failure(self):
        self.run_group(True)

    def test_reentrancy(self):
        f = Flights()
        with self.assertRaises(RuntimeError):
            f.execute("op", lambda: f.execute("op", lambda: 1))
        self.assertFalse(f.active)
        self.assertEqual(f.execute(None, lambda: f.execute(None, lambda: 1)), 1)

    def test_boundaries(self):
        tool = "shop_get_price"
        rt = SimpleNamespace(
            turn=1,
            step=1,
            clock=lambda: 1,
            auth_epoch=0,
            data_epoch=0,
            stats={},
            _authorized_until={"shop": 10},
        )
        a = SimpleNamespace(
            dataset="lab",
            lab_contract={tool: dict(kind="read", principal="shop")},
            tokens={"shop": "A"},
            scope="task",
            scope_for=lambda n: "user",
            subject_of=lambda n: "p",
            runtime=rt,
        )

        def key(n=tool, x="s", op="id"):
            return identity(a, n, {"sku": x}, op)

        original = key()
        self.assertIsNotNone(original)
        for n in (
            "bank_get_balance",
            "shop_place_order",
            "supervisor__show_account_passwords",
            "auth_login",
            "missing",
        ):
            self.assertIsNone(key(n))
        self.assertIsNone(key(op=None))
        self.assertNotEqual(key(op="other"), original)
        self.assertNotEqual(key(x="other"), original)
        self.assertIsNone(identity(a, tool, {"token": "opaque"}, "id"))
        for attr in ("turn", "step", "data_epoch", "auth_epoch"):
            setattr(rt, attr, getattr(rt, attr) + 1)
            self.assertNotEqual(key(), original)
            setattr(rt, attr, getattr(rt, attr) - 1)
        a.tokens["shop"] = "B"
        self.assertNotEqual(key(), original)
        rt._authorized_until["shop"] = 1
        self.assertIsNone(key())
        a.tokens.clear()
        self.assertIsNone(key())


if __name__ == "__main__":
    unittest.main()
