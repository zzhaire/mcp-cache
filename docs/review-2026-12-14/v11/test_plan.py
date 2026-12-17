import unittest
from types import SimpleNamespace
from plan import *


class Host:
    def __init__(self):
        self.scope = "host"
        self.scope_for = lambda name: "task"
        self.subject_of = lambda name: "shop+actor"
        self.tokens = {"shop": "token"}
        self.lab_contract = {
            n: {"kind": "read", "principal": "shop", "fresh_class": "static"}
            for n in [LIST, ITEM]
        }
        self.runtime = SimpleNamespace(
            auth_epoch=0,
            _lapse_authorizations=lambda: None,
            clock=lambda: 1,
            _authorized_until={"shop": 80},
        )


ask = "Tell me the category of the shop items named Pen and Lamp."
items = [{"sku": "X31", "name": "Pen"}, {"sku": "Y68", "name": "Lamp"}]
discover = [dict(name=LIST, arguments={})]


class Routing(unittest.TestCase):
    def setUp(self):
        self.h = Host()
        self.calls = Counter()
        self.item = {"sku": "X31", "name": "Pen", "category": "office"}

        def fetch(h, n, a, op):
            self.calls[n] += 1
            if n == LIST:
                return items
            if n == BAL:
                return dict(account="checking", balance=self.calls[n])
            return self.item.copy()

        self.fetch = fetch
        self.init("shared")

    def init(self, mode):
        self.pl = Planner(mode)
        self.call = self.pl.intercept(self.fetch)
        self.pl.start(0, "agent1", ask)
        self.assertEqual(discover, self.pl.filter(discover))
        self.call(self.h, LIST, {}, None)
        self.pl.start(1, "agent2", ask)

    def test_binding(self):
        for field in (
            "host",
            "task",
            "subject",
            "token",
            "epoch",
            "expired",
            "contract",
        ):
            with self.subTest(field):
                self.setUp()
                if field == "host":
                    self.h.scope = "other"
                elif field == "task":
                    self.h.scope_for = lambda n: "task2"
                elif field == "subject":
                    self.h.subject_of = lambda n: "other"
                elif field == "token":
                    self.h.tokens["shop"] = "new"
                elif field == "epoch":
                    self.h.runtime.auth_epoch = 2
                elif field == "expired":
                    self.h.runtime.clock = lambda: 80
                else:
                    self.h.lab_contract[ITEM] = {}
                self.assertEqual(discover, self.pl.filter(discover))

    def test_live_fields_and_balance(self):
        self.assertEqual(self.pl.filter(discover), [])
        self.item["category"] = "O-07"
        self.assertEqual(
            self.call(self.h, ITEM, {"sku": "X31"}, None)["category"], "O-07"
        )
        self.assertEqual(self.pl.stats["verified"], 1)
        for i in range(1, 6):
            self.assertEqual(
                self.call(self.h, BAL, {"account": "checking"}, None)["balance"], i
            )
        self.assertEqual(self.pl.responses, {})

    def test_private_and_other_queries(self):
        self.init("private")
        self.assertEqual(self.pl.filter(discover), discover)
        self.pl.start(2, "agent1", ask)
        self.assertEqual(self.pl.filter(discover), [])
        self.init("shared")
        for q in (
            "List all items. " + ask,
            "Give the directory then " + ask,
            ask.replace("Pen", "Desk"),
            "查询所有商品",
            ask.replace("Lamp", "pen"),
        ):
            self.pl.start(3, "agent2", q)
            self.assertEqual(self.pl.filter(discover), discover)
        self.pl.start(4, "agent2", ask)
        for calls in (
            [{"name": LIST, "arguments": {}, "as": "list"}],
            discover + [dict(name="shop_place_order", arguments={})],
        ):
            self.assertEqual(self.pl.filter(calls), calls)

    def test_mismatch_blocked(self):
        for k, v in (("sku", "other"), ("name", "Desk")):
            self.setUp()
            self.assertEqual(self.pl.filter(discover), [])
            self.item[k] = v
            with self.assertRaises(ValueError):
                self.call(self.h, ITEM, {"sku": "X31"}, None)
            self.assertEqual(self.pl.routes, {})
            self.assertEqual(self.pl.stats["verified"], 0)

    def test_invalid_index(self):
        for i in (
            None,
            [],
            items + [dict(sku="X31", name="Another")],
            items + [dict(sku="another", name="PEN")],
            [dict(name="A", sku="sku", extra="unknown")],
        ):
            self.assertEqual(index(i), {})

    def test_no_disclosure_on_denial(self):
        def deny(*args):
            raise PermissionError()

        self.pl.filter(discover)
        with self.assertRaises(PermissionError):
            self.pl.intercept(deny)(self.h, ITEM, {"sku": "X31"}, None)
        self.assertEqual(self.pl.routes, {})
        self.assertEqual(self.pl.responses, {})


if __name__ == "__main__":
    unittest.main()
