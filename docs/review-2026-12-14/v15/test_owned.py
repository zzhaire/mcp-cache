"""Host-only safety tests. No task, answer key, or future event access."""

import unittest
import test_host
from owned import OwnedPlan, OwnedResult, mine
from hostplan import call, BAL, ACCOUNTS
from respond import fields, select


class TestOwned(test_host.TestPlan):
    def setUp(self):
        super().setUp()
        self.plan = OwnedPlan("batch")
        self.result = OwnedResult()
        self.result.begin(self.query, self.access)
        self.other = {"account": "third", "owner": "bob"}

    def capture(self, name="a", value=10):
        self.result.capture(BAL, dict(account=name), dict(account=name, balance=value))

    def test_filtered_list(self):
        self.seed()
        self.begin()
        self.plan.decide({})
        all_rows = [self.other, *self.rows]
        self.plan.observe([(call(ACCOUNTS), all_rows)])
        self.assertEqual(
            self.plan.decide({})[1], [call(BAL, account="b"), call(BAL, account="a")]
        )
        self.result.capture(ACCOUNTS, {}, all_rows)
        self.capture()
        self.assertIsNone(self.result.answer())
        self.capture("b", 0)
        self.assertEqual(self.result.answer(), "a balance: 10; b balance: 0")
        self.result.begin(self.query, self.access)
        self.assertIsNone(self.result.answer())

    def test_changed_owner(self):
        self.seed()
        self.begin()
        self.plan.decide({})
        moved = [self.rows[0], dict(account="b", owner="bob")]
        self.plan.observe([(call(ACCOUNTS), moved)])
        self.assertIsNone(self.plan.decide({}))
        self.result.capture(ACCOUNTS, {}, moved)
        self.capture()
        self.capture("b")
        self.assertIsNone(self.result.answer())

    def test_malformed_list(self):
        for rows in (
            None,
            [],
            [{}],
            [self.other],
            self.rows + [dict(account="a", owner="bob")],
            self.rows + [dict(account="c", owner="")],
        ):
            self.assertEqual(mine(rows, "bank+alice"), [])
        self.assertEqual(mine(self.rows, None), [])

    def test_changed_identity(self):
        self.result.capture(ACCOUNTS, {}, self.rows[:1])
        self.capture()
        self.assertTrue(self.result.answer())
        self.access.runtime.auth_epoch += 1
        self.assertIsNone(self.result.answer())
        self.access.runtime.auth_epoch -= 1
        self.access.subject_of = lambda n: "bank+bob"
        self.assertIsNone(self.result.answer())

    def test_inconsistent_login(self):
        self.result.begin(
            "Credentials for the bank and the shop: username bob, password fake. Sign in to the bank and the shop. Tell me: the a balance.",
            self.access,
        )
        self.capture()
        self.assertIsNone(self.result.answer())

    def test_fail_closed(self):
        for n, response in [
            ("auth_login", {}),
            ("auth_login", dict(error="unauthorized")),
            ("bank_transfer", dict(ok=True)),
            ("auth_logout", {}),
        ]:
            self.result.begin("Tell me: the a balance.", self.access)
            self.result.capture(n, {}, response)
            self.capture()
            self.assertIsNone(self.result.answer())

    def test_wrong_values(self):
        for v in (None, False, {}, float("nan"), float("inf"), "22"):
            self.result.begin("Tell me: the a balance.", self.access)
            self.capture(value=v)
            self.assertIsNone(self.result.answer())
        self.assertIsNone(select(BAL, dict(account="a"), dict(account="b", balance=5)))
        self.assertIsNone(fields("Tell me: the balance of credit card ."))

    def test_no_credentials(self):
        self.result.begin("Tell me: the a balance.", self.access)
        self.result.capture("auth_login", {}, dict(session="secret"))
        self.result.capture(
            BAL, dict(account="a"), dict(account="a", balance=0, token="secret")
        )
        self.assertEqual(self.result.answer(), "a balance: 0")
        self.capture()
        self.assertIsNone(self.result.answer())


if __name__ == "__main__":
    unittest.main()
