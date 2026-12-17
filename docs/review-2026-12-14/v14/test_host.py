"""Host unit tests without a reference actor, task script or hidden event data."""

import sys, unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v11"))
from hostplan import HostPlan, parse, call, BAL, ACCOUNTS, PRICE, STOCK, APP
from exp_core.lab.world import TOOLS


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.plan = HostPlan("batch")
        self.access = SimpleNamespace(
            runtime=SimpleNamespace(
                auth_epoch=0, clock=lambda: 0, _authorized_until={"shop": 2, "bank": 2}
            ),
            scope="test",
            scope_for=lambda n: "test",
            subject_of=lambda n: APP[n] + "+alice",
            tokens={"bank": "b", "shop": "s"},
            lab_contract={
                n: dict(s, principal=s["app"] if s["auth"] else None)
                for n, s in TOOLS.items()
            },
        )
        self.query = "Tell me: the balance of every bank account that belongs to me."
        self.rows = [dict(account=x, owner="alice") for x in ("a", "b")]

    def begin(self, q=None, selected=False):
        self.plan.begin(
            q or self.query,
            self.access,
            "reader",
            "t",
            [{"name": n} for n in TOOLS],
            selected,
        )

    def seed(self):
        self.begin()
        self.assertEqual(self.plan.decide({}), ("directory", [call(ACCOUNTS)]))
        self.plan.observe([(call(ACCOUNTS), self.rows)])
        self.assertIsNone(self.plan.decide({}))
        self.plan.observe(
            [(call(BAL, account=n), dict(account=n, balance=18)) for n in ("b", "a")]
        )
        self.plan.finish()

    def test_execute(self):
        self.seed()
        self.begin()
        self.assertEqual(self.plan.decide({})[1], [call(ACCOUNTS)])
        self.plan.observe([(call(ACCOUNTS), self.rows)])
        self.assertEqual(
            self.plan.decide({})[1], [call(BAL, account="b"), call(BAL, account="a")]
        )
        self.assertIsNone(self.plan.decide({}))

    def test_changed_members(self):
        self.seed()
        for live in (
            [],
            self.rows[:1],
            self.rows + [self.rows[1]],
            self.rows + [dict(account="c", owner="alice")],
        ):
            self.begin()
            self.plan.decide({})
            self.plan.observe([(call(ACCOUNTS), live)])
            self.assertIsNone(self.plan.decide({}))

    def test_revoke(self):
        self.seed()
        self.begin()
        self.plan.decide({})
        self.plan.observe([(call(ACCOUNTS), self.rows)])
        self.access.runtime.auth_epoch += 1
        self.assertIsNone(self.plan.decide({}))

    def test_prefetch_priority(self):
        self.begin("What is the checking balance now?", True)
        self.assertIsNone(self.plan.decide({}))

    def test_no_write(self):
        self.begin("Order 1 of sku-lamp. Then: Tell me: the stock of sku-lamp.")
        self.assertIsNone(self.plan.decide({}))
        self.plan.observe(
            [(call("shop_place_order", sku="sku-lamp", quantity=1), {"id": "order"})]
        )
        self.assertEqual(self.plan.decide({})[1], [call(STOCK, sku="sku-lamp")])

    def test_failed_write(self):
        self.begin("Order 1 of sku-lamp. Then: Tell me: the stock of sku-lamp.")
        self.plan.observe(
            [
                (
                    call("shop_place_order", sku="sku-lamp", quantity=1),
                    {"error": "unauthorized"},
                )
            ]
        )
        self.assertIsNone(self.plan.decide({}))

    def test_ambiguity(self):
        for q in (
            "Do not tell me: the checking balance.",
            "Tell me: the checking balance twice.",
            "Tell me: the checking balance, the checking balance.",
            "Tell me: the checking balance and transfer it.",
            "查一下余额。",
            "Tell me: the category of the shop items named Pen and Pen.",
        ):
            self.assertIsNone(parse(q))

    def test_unknown_tool(self):
        self.begin("Tell me: the current price of sku-chair, the stock of sku-chair.")
        self.plan.tools.remove(PRICE)
        self.assertIsNone(self.plan.decide({}))


if __name__ == "__main__":
    unittest.main()
