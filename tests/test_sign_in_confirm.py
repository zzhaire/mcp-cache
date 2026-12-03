"""A server can drop a sign-in without telling the host. What was read under
it is handed over only in a turn in which the server has accepted that sign-in
(``session.confirm_sign_in: turn``)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core import runner  # noqa: E402
from exp_core.lab.harness import load_tasks, run_gold  # noqa: E402
from exp_core.runtime import AccessFailure  # noqa: E402
from exp_core.scheduler import Scheduler  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402
from exp_core.settings import DATA  # noqa: E402

BALANCE = {"server": "lab", "app": "bank", "tool": "bank_get_balance", "principal": "bank",
           "fresh_class": "slow", "reads": ["bank/balance"], "affects": []}
PRICE = {"server": "lab", "app": "shop", "tool": "shop_get_price", "principal": None,
         "fresh_class": "slow", "reads": ["shop/price"], "affects": []}


def identity(name, arguments):
    return json.dumps(["S", name, arguments], sort_keys=True)


class Server:
    """Counts the calls that reach it; refuses the bank once the sign-in is dropped."""

    def __init__(self):
        self.calls, self.signed_in = [], True

    def read(self, runtime, name, arguments, meta):
        def fetch():
            self.calls.append(name)
            if meta["principal"] and not self.signed_in:
                raise AccessFailure("unauthorized", outcome="not_executed")
            return {"value": 500}
        return runtime.call(name, arguments, fetch, readonly=True, scope="S", meta=meta)


def host(confirm="turn"):
    policy = resolve("unified")
    policy["session"]["confirm_sign_in"] = confirm
    runtime = Scheduler(policy, clock=lambda: 0.0)
    runtime.save_credential("svc", "bank+alice", ["account"], "tok", valid_until=3600,
                            principal="bank")
    return runtime, Server()


class ConfirmedPerTurn(unittest.TestCase):
    def test_the_first_read_under_a_sign_in_in_a_turn_goes_to_the_server(self):
        runtime, server = host()
        for account in ("checking", "savings"):
            server.read(runtime, "bank_get_balance", {"account": account}, BALANCE)
        server.read(runtime, "bank_get_balance", {"account": "checking"}, BALANCE)
        self.assertEqual(len(server.calls), 2)  # within the turn: answered by the host
        runtime.end_turn()
        held = identity("bank_get_balance", {"account": "savings"})
        self.assertFalse(runtime.valid_read(held)[0])  # not published before the check
        self.assertEqual(list(runtime.iter_valid_reads()), [])
        server.read(runtime, "bank_get_balance", {"account": "checking"}, BALANCE)
        self.assertEqual(len(server.calls), 3)  # one request confirms the sign-in
        self.assertTrue(runtime.valid_read(held)[0])  # and covers the rest of the turn
        server.read(runtime, "bank_get_balance", {"account": "savings"}, BALANCE)
        self.assertEqual(len(server.calls), 3)
        self.assertEqual(runtime.stats["M2_sign_in_checks"], 1)

    def test_a_dropped_sign_in_is_found_out_and_nothing_read_under_it_is_served(self):
        runtime, server = host()
        for account in ("checking", "savings"):
            server.read(runtime, "bank_get_balance", {"account": account}, BALANCE)
        runtime.end_turn()
        server.signed_in = False  # the server tells nobody
        with self.assertRaises(AccessFailure) as refused:
            server.read(runtime, "bank_get_balance", {"account": "checking"}, BALANCE)
        self.assertEqual(refused.exception.code, "unauthorized")
        # The adapter drops the authorization on such a refusal (exp_core/access.py).
        runtime.invalidate_authorization("bank")
        self.assertFalse(runtime.valid_read(identity("bank_get_balance",
                                                     {"account": "savings"}))[0])

    def test_a_read_that_needs_no_sign_in_is_not_checked(self):
        runtime, server = host()
        server.read(runtime, "shop_get_price", {"sku": "desk"}, PRICE)
        runtime.end_turn()
        server.read(runtime, "shop_get_price", {"sku": "desk"}, PRICE)
        self.assertEqual(len(server.calls), 1)
        self.assertTrue(runtime.valid_read(identity("shop_get_price", {"sku": "desk"}))[0])

    def test_without_the_rule_the_host_serves_what_it_holds(self):
        runtime, server = host("never")
        server.read(runtime, "bank_get_balance", {"account": "checking"}, BALANCE)
        runtime.end_turn()
        server.signed_in = False
        self.assertEqual(server.read(runtime, "bank_get_balance", {"account": "checking"},
                                     BALANCE), {"value": 500})
        self.assertEqual(len(server.calls), 1)

    def test_the_unified_preset_has_the_rule(self):
        for preset in ("unified", "unified_hits"):
            self.assertEqual(resolve(preset)["session"]["confirm_sign_in"], "turn")


@unittest.skipUnless((DATA / "recon-bfcl-cases.json").is_file(),
                     "the rebuilt benchmark cases are not present")
class RevokedByTheServer(unittest.TestCase):
    def test_nothing_is_delivered_after_the_server_dropped_the_sign_in(self):
        task = load_tasks()["recon-bfcl-133-auth_revoked"]
        without = resolve("unified")
        without["session"]["confirm_sign_in"] = "never"
        before = run_gold(task, runner.resolve_policy("ours", {"scheduler": without}))
        after = run_gold(task, runner.resolve_policy("ours", {"scheduler": "unified"}))
        self.assertEqual(before["delivery"]["after_revocation"], 1)
        self.assertEqual(after["delivery"]["after_revocation"], 0)
        self.assertTrue(after["oracle"]["success"])


if __name__ == "__main__":
    unittest.main()
