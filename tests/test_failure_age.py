"""A failure is published only while it still says something (codex review
2026-12-03, item 3): it ages out after recovery.failure_ttl steps, as it does
when it is reused for a call, and a later success of the same request retires
it. Before, both stayed in the runtime block until the state they touched
changed."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.runtime import AccessFailure  # noqa: E402
from exp_core.scheduler import Scheduler  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402
from ours.publication import collect_operations  # noqa: E402

STOCK = {"server": "lab", "app": "shop", "tool": "shop_stock", "principal": None,
         "fresh_class": "slow", "reads": ["shop/stock"], "affects": []}


def refuse(code="busy", retryable=False):
    def fetch():
        raise AccessFailure(code, retryable=retryable, outcome="not_executed")
    return fetch


class FailureAge(unittest.TestCase):
    def setUp(self):
        self.runtime = Scheduler(resolve("unified"), clock=lambda: 0.0)
        self.runtime.advance_step()

    def published(self):
        return [item["name"] for item in collect_operations(self.runtime)]

    def refused(self, op="f1", code="out_of_stock", retryable=False, meta=STOCK):
        with self.assertRaises(AccessFailure):
            self.runtime.call("shop_stock", {"sku": "desk"}, refuse(code, retryable),
                              readonly=True, operation_id=op, scope="S", meta=meta)

    def test_a_failure_is_listed_for_failure_ttl_steps_then_dropped(self):
        ttl = self.runtime.policy["recovery"]["failure_ttl"]
        self.refused()
        for _ in range(ttl - 1):
            self.runtime.advance_step()
            self.assertEqual(self.published(), ["shop_stock"])
        self.runtime.advance_step()
        self.assertEqual(self.published(), [])

    def test_a_later_success_of_the_same_request_retires_it(self):
        # A busy server: the same request may succeed a step later.
        self.refused(code="busy", retryable=True)
        self.runtime.advance_step()
        self.runtime.call("shop_stock", {"sku": "desk"}, lambda: {"sku": "desk", "n": 3},
                          readonly=True, operation_id="ok1", scope="S", meta=STOCK)
        self.assertEqual(self.published(), [])

    def test_a_success_of_another_request_does_not(self):
        self.refused()
        self.runtime.call("shop_stock", {"sku": "lamp"}, lambda: {"sku": "lamp", "n": 1},
                          readonly=True, operation_id="ok1", scope="S", meta=STOCK)
        self.assertEqual(self.published(), ["shop_stock"])

    def test_a_failure_after_a_success_is_listed(self):
        live = {**STOCK, "fresh_class": "strict"}  # never served from the cache
        self.runtime.call("shop_stock", {"sku": "desk"}, lambda: {"sku": "desk", "n": 3},
                          readonly=True, operation_id="ok1", scope="S", meta=live)
        self.runtime.advance_step()
        self.refused(op="f2", meta=live)
        self.assertEqual(self.published(), ["shop_stock"])

    def test_an_uncertain_write_stays_until_reconciled(self):
        meta = {"server": "lab", "app": "bank", "tool": "bank_transfer", "principal": None,
                "affects": ["bank/balance"]}

        def lost():
            raise AccessFailure("timeout", outcome="unknown")
        with self.assertRaises(AccessFailure):
            self.runtime.call("bank_transfer", {"amount": 5}, lost, operation_id="w1",
                              scope="S", meta=meta)
        for _ in range(10):
            self.runtime.advance_step()
        self.assertEqual(self.published(), ["bank_transfer"])

    def test_without_failure_ages_a_failure_does_not_age(self):
        runtime = Scheduler(resolve("ablation_current"), clock=lambda: 0.0)
        runtime.advance_step()
        with self.assertRaises(AccessFailure):
            runtime.call("shop_stock", {"sku": "desk"}, refuse("out_of_stock"), readonly=True,
                         operation_id="f1", scope="S", meta=STOCK)
        for _ in range(10):
            runtime.advance_step()
        self.assertEqual([i["name"] for i in collect_operations(runtime)], ["shop_stock"])


if __name__ == "__main__":
    unittest.main()
