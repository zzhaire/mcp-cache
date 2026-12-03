"""A server that turns a session away says the host's sign-in is no longer
good. What was read under that sign-in must not be handed over after the host
signs in again on its own (codex review 2026-12-03, item 4). Before, the
values survived: invalidation ran only when the retry failed as well, and a
renewal kept the reads (coupling rule auth_upgrade_keeps_m2)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.runtime import AccessFailure  # noqa: E402
from exp_core.scheduler import Scheduler  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402

BALANCE = {"server": "lab", "app": "bank", "tool": "bank_get_balance", "principal": "bank",
           "fresh_class": "slow", "reads": ["bank/balance/checking"], "affects": []}
HISTORY = {"server": "lab", "app": "bank", "tool": "bank_history", "principal": "bank",
           "fresh_class": "strict", "reads": ["bank/history"], "affects": []}
STOCK = {"server": "lab", "app": "shop", "tool": "shop_stock", "principal": "shop",
         "fresh_class": "slow", "reads": ["shop/stock"], "affects": []}


class RefreshAfterRefusal(unittest.TestCase):
    def setUp(self):
        self.now = {"t": 0.0}
        self.runtime = Scheduler(resolve("unified"), clock=lambda: self.now["t"],
                                 sleep=lambda s: None)
        self.logins = 0

        def login():
            self.logins += 1
            self.runtime.save_credential("svc", "bank+alice", ["account"], f"tok{self.logins}",
                                         valid_until=600, principal="bank")
            return f"tok{self.logins}", 600
        self.runtime.refreshers["bank"] = login
        login()
        self.runtime.save_credential("svc", "shop+alice", ["account"], "s", valid_until=600,
                                     principal="shop")
        self.runtime.advance_step()
        self.served = []

    def read(self, name, meta, value, op):
        def fetch():
            self.served.append(name)
            return value
        return self.runtime.execute(name, {}, fetch, readonly=True, operation_id=op,
                                    scope="S", meta=meta)

    def refused_once(self):
        """bank_history: the server turns the session away once, then accepts."""
        state = {"n": 0}

        def fetch():
            state["n"] += 1
            if state["n"] == 1:
                raise AccessFailure("unauthorized", outcome="not_executed")
            return {"rows": []}
        return self.runtime.execute("bank_history", {}, fetch, readonly=True,
                                    operation_id="h1", scope="S", meta=HISTORY)

    def test_reads_under_the_refused_sign_in_are_fetched_again(self):
        self.read("bank_get_balance", BALANCE, {"balance": 500}, "r1")
        self.read("shop_stock", STOCK, {"n": 3}, "s1")
        self.refused_once()
        self.assertEqual(self.logins, 2)
        self.runtime.advance_step()
        self.served.clear()
        self.read("bank_get_balance", BALANCE, {"balance": 400}, "r2")
        self.read("shop_stock", STOCK, {"n": 3}, "s2")
        # The bank read goes to the server again; another sign-in's read does not.
        self.assertEqual(self.served, ["bank_get_balance"])

    def test_a_write_turned_away_is_sent_once_under_the_new_sign_in(self):
        transfer = {"server": "lab", "app": "bank", "tool": "bank_transfer", "principal": "bank",
                    "affects": ["bank/balance/checking"]}
        sent = []

        def fetch():
            sent.append(1)
            if len(sent) == 1:
                raise AccessFailure("unauthorized", outcome="not_executed")
            return {"id": "tr-1"}
        result = self.runtime.execute("bank_transfer", {"amount": 5}, fetch, operation_id="w1",
                                      scope="S", meta=transfer)
        self.assertEqual((result, len(sent), self.logins), ({"id": "tr-1"}, 2, 2))

    def test_a_write_with_an_unknown_outcome_is_not_resent_after_signing_in(self):
        transfer = {"server": "lab", "app": "bank", "tool": "bank_transfer", "principal": "bank",
                    "affects": ["bank/balance/checking"]}
        sent = []

        def fetch():
            sent.append(1)
            raise AccessFailure("timeout", outcome="unknown")
        with self.assertRaises(AccessFailure):
            self.runtime.execute("bank_transfer", {"amount": 5}, fetch, operation_id="w1",
                                 scope="S", meta=transfer)
        self.assertEqual(len(sent), 1)

    def test_a_renewal_before_expiry_still_keeps_the_reads(self):
        # Signing in again on the host's own schedule (not after a refusal) says
        # nothing against the old session: auth_upgrade_keeps_m2 still applies.
        self.read("bank_get_balance", BALANCE, {"balance": 500}, "r1")
        self.runtime.refreshers["bank"]()
        self.runtime.advance_step()
        self.served.clear()
        self.read("bank_get_balance", BALANCE, {"balance": 500}, "r2")
        self.assertEqual(self.served, [])


if __name__ == "__main__":
    unittest.main()
