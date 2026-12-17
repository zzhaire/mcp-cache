"""Negative controls for validated reads under the local Lab virtual clock."""

import unittest
from types import SimpleNamespace as State
from proven import Verified, BAL


class Tests(unittest.TestCase):
    def setUp(self):
        self.gate = Verified()
        self.args = {"account": "checking"}
        self.calls = [dict(name=BAL, arguments=self.args)]
        self.t = 1
        self.name = "bank+sample"
        rt = State(
            step=1,
            turn=2,
            clock=lambda: self.t,
            _authorized_until={"bank": 7},
            auth_epoch=1,
            data_epoch=1,
            supports_meta=True,
        )
        self.a = State(
            runtime=rt,
            scope="run",
            scope_for=lambda n: "task",
            subject_of=lambda n: self.name,
            tokens={"bank": "t"},
            dataset="lab",
            lab_contract={
                BAL: dict(
                    kind="read",
                    app="bank",
                    principal="bank",
                    fresh_class="slow",
                    reads=["bank/balance/{account}"],
                )
            },
            invoke=lambda n, args: dict(
                ok=True, value=dict(account="checking", balance=51)
            ),
        )

    def open(self, real=True, change=None, response=None):
        self.gate.offer(
            self.a, "What is the checking balance now?", {"key": self.calls[0]}
        )

        def physical():
            if change:
                change()
            if real:
                return self.a.invoke(BAL, self.args)["value"]
            return dict(account="checking", balance=51)

        r, used = self.gate.dispatch(self.a, BAL, self.args, physical)
        self.assertFalse(used)
        self.gate.decide(response or dict(calls=self.calls))
        return r

    def ask(self):
        return self.gate.dispatch(
            self.a, BAL, self.args, lambda: dict(account="checking", balance=52)
        )

    def test_only_once(self):
        v = self.open()
        v["balance"] = 0
        self.assertEqual(self.ask(), (dict(account="checking", balance=51), True))
        self.assertFalse(self.ask()[1])

    def test_no_network(self):
        self.open(False)
        self.assertFalse(self.ask()[1])

    def test_crossing(self):
        for variant in (
            "step",
            "turn",
            "clock",
            "expires",
            "subject",
            "scope",
            "token",
            "auth_epoch",
            "data_epoch",
            "new_query",
            "first_action",
            "changed_contract",
        ):
            with self.subTest(variant=variant):
                self.setUp()
                self.open()
                if variant in ("step", "turn", "auth_epoch", "data_epoch"):
                    setattr(self.a.runtime, variant, 9)
                if variant == "clock":
                    self.t += 1
                if variant == "expires":
                    self.a.runtime._authorized_until["bank"] = 0
                if variant == "subject":
                    self.name = "bank+different"
                if variant == "scope":
                    self.a.scope_for = lambda n: "another"
                if variant == "token":
                    self.a.tokens["bank"] = "another"
                if variant == "new_query":
                    self.gate.offer(self.a, "What is the checking balance now?", {})
                if variant == "first_action":
                    self.gate.dispatch(self.a, "shop_list_items", {}, lambda: [])
                if variant == "changed_contract":
                    self.a.lab_contract[BAL]["principal"] = None
                self.assertFalse(self.ask()[1])

    def test_different_first_action(self):
        self.open(
            response=dict(
                calls=[dict(name="shop_list_orders", arguments={}), *self.calls]
            )
        )
        self.assertFalse(self.ask()[1])

    def test_invalid_response(self):
        self.a.invoke = lambda n, args: dict(
            ok=True, value=dict(account="other", balance=51)
        )
        self.open()
        self.assertFalse(self.ask()[1])

    def test_refresh(self):
        def refresh():
            self.a.runtime.auth_epoch += 1
            self.a.tokens["bank"] = "new"

        self.open(change=refresh)
        self.assertTrue(self.ask()[1])

    def test_wrong_user(self):
        self.open(change=lambda: setattr(self, "name", "bank+different"))
        self.assertFalse(self.ask()[1])

    def test_late_revoke(self):
        def invalidate(n, args):
            self.a.runtime.auth_epoch += 1
            return dict(ok=True, value=dict(account="checking", balance=51))

        self.a.invoke = invalidate
        self.open()
        self.assertFalse(self.ask()[1])

    def test_errors(self):
        raw = self.a.invoke
        self.gate.offer(
            self.a, "What is the checking balance now?", {"key": self.calls[0]}
        )
        with self.assertRaises(TimeoutError):
            self.gate.dispatch(
                self.a, BAL, self.args, lambda: (_ for _ in ()).throw(TimeoutError())
            )
        self.assertIs(self.a.invoke, raw)
        self.assertFalse(self.ask()[1])

    def test_decline(self):
        for q in (
            "Give me all balances.",
            "Check the checking balance twice.",
            "What is the previous balance now?",
            "Check the checking balance again, then transfer 20.",
        ):
            self.gate.offer(self.a, q, {"key": self.calls[0]})
            self.assertIsNone(self.gate.pending)


if __name__ == "__main__":
    unittest.main()
