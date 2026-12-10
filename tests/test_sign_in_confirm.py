"""A server can drop a sign-in without telling the host. What was read under
it is handed over only in a turn in which the server has accepted that sign-in
(``session.confirm_sign_in: turn``)."""
import glob
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core import runner  # noqa: E402
from exp_core.lab.harness import load_tasks, run_gold  # noqa: E402
from exp_core.lab.selfcheck import SEED, scripted_agent  # noqa: E402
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

    def test_held_back_results_are_listed_by_sign_in(self):
        runtime, server = host("turn_ahead")
        for account in ("checking", "savings"):
            server.read(runtime, "bank_get_balance", {"account": account}, BALANCE)
        server.read(runtime, "shop_get_price", {"sku": "desk"}, PRICE)
        self.assertEqual(runtime.unconfirmed_reads(), {})  # confirmed in this turn
        runtime.end_turn()
        pending = runtime.unconfirmed_reads()
        self.assertEqual(set(pending), {"bank"})  # the price needs no sign-in
        self.assertEqual(pending["bank"][0],  # newest first
                         identity("bank_get_balance", {"account": "savings"}))
        server.read(runtime, "bank_get_balance", {"account": "checking"}, BALANCE)
        self.assertEqual(runtime.unconfirmed_reads(), {})

    def test_a_lease_covers_the_next_turns_and_then_runs_out(self):
        runtime, server = host("turn_ahead")
        runtime.policy["session"]["confirm_every_turns"] = 2
        server.read(runtime, "bank_get_balance", {"account": "checking"}, BALANCE)
        held = identity("bank_get_balance", {"account": "checking"})
        runtime.end_turn()
        self.assertTrue(runtime.valid_read(held)[0])  # still inside the lease
        self.assertEqual(runtime.unconfirmed_reads(), {})
        runtime.end_turn()
        self.assertFalse(runtime.valid_read(held)[0])  # the lease has run out
        self.assertEqual(set(runtime.unconfirmed_reads()), {"bank"})

    def test_nothing_is_held_back_without_the_rule(self):
        runtime, server = host("never")
        server.read(runtime, "bank_get_balance", {"account": "checking"}, BALANCE)
        runtime.end_turn()
        self.assertEqual(runtime.unconfirmed_reads(), {})

    def test_the_unified_presets_trust_the_sign_in_and_the_control_confirms_it(self):
        for preset in ("unified", "unified_hits", "unified_match", "unified_team"):
            self.assertEqual(resolve(preset)["session"]["confirm_sign_in"], "never")
        self.assertEqual(resolve("unified_confirm")["session"]["confirm_sign_in"], "turn_ahead")


@unittest.skipUnless((DATA / "recon-bfcl-cases.json").is_file(),
                     "the rebuilt benchmark cases are not present")
class RevokedByTheServer(unittest.TestCase):
    def test_nothing_is_delivered_after_the_server_dropped_the_sign_in(self):
        task = load_tasks()["recon-bfcl-133-auth_revoked"]
        before = run_gold(task, runner.resolve_policy("ours", {"scheduler": "unified"}))
        after = run_gold(task, runner.resolve_policy("ours", {"scheduler": AHEAD}))
        self.assertEqual(before["delivery"]["after_revocation"], 1)
        self.assertEqual(after["delivery"]["after_revocation"], 0)
        self.assertTrue(after["oracle"]["success"])


AHEAD = {"base": "unified", "overrides": {"session": {"confirm_sign_in": "turn_ahead"}}}
LATE = {"base": "unified", "overrides": {"session": {"confirm_sign_in": "turn"}}}
from ours.publication import REPLACEMENTS_PREFACE as PREFIX


def run_scripted(task_id, scheduler):
    """The real runner with the reference-solution agent: ``(row, reads_in_block)``,
    where the second counts the agent's reads the host's block already held."""
    task = load_tasks()[task_id]
    inner, held = scripted_agent(task), {"n": 0}

    def generate(model, context, trace, *args, **kwargs):
        start = context.index("Conversation:\n") + len("Conversation:\n")
        messages, _ = json.JSONDecoder().raw_decode(context[start:])
        block = [m["content"] for m in messages if m["role"] == "runtime"][-1:]
        shown = set()
        if block and PREFIX in block[0]:
            items, _ = json.JSONDecoder().raw_decode(
                block[0][block[0].index(PREFIX) + len(PREFIX):])
            shown = {(i["call"], json.dumps(i["arguments"], sort_keys=True)) for i in items}
        response, usage = inner(model, context, trace, *args, **kwargs)
        held["n"] += sum((call["name"], json.dumps(call["arguments"], sort_keys=True)) in shown
                         for call in response["calls"])
        return response, usage

    with tempfile.TemporaryDirectory() as temp, \
            mock.patch.object(runner, "generate", generate), mock.patch("builtins.print"):
        runner.run_task("lab", task_id, "scripted", "ours", Path(temp), max_steps=16,
                        policy={"scheduler": scheduler}, case_id=task_id, case_split="dev",
                        seed=SEED, lab_options={"audit": True})
        row = json.loads(Path(glob.glob(f"{temp}/*.result.json")[0]).read_text())
    return row, held["n"]


@unittest.skipUnless((DATA / "recon-appworld-cases.json").is_file(),
                     "the rebuilt benchmark cases are not present")
class ConfirmedAhead(unittest.TestCase):
    def test_the_host_confirms_the_sign_in_so_a_new_session_is_shown_what_was_read(self):
        task = "recon-appworld-22cc237_1-gain_handoff"
        late, late_held = run_scripted(task, LATE)
        ahead, ahead_held = run_scripted(task, AHEAD)
        self.assertEqual(late["sign_in_confirm_reads"], 0)
        self.assertGreater(ahead["sign_in_confirm_reads"], 0)
        self.assertGreater(ahead_held, late_held)
        self.assertTrue(ahead["oracle"]["success"])

    def test_nothing_is_delivered_after_the_server_dropped_the_sign_in(self):
        row, _ = run_scripted("recon-bfcl-133-auth_revoked", AHEAD)
        self.assertEqual(row["delivery"]["after_revocation"], 0)
        self.assertTrue(row["oracle"]["success"])


if __name__ == "__main__":
    unittest.main()
