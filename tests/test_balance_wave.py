"""Boundary cases for simultaneous current-balance queries."""

from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock

from ours.balance_wave import Binding, Demand, group, read_round


class BalanceWave(TestCase):
    def setUp(self):
        self.auth = Binding("service", "t", "user", 1)
        self.pair = [Demand(a, "x", self.auth, True) for a in ("a", "b")]

    def test_independent_by_default(self):
        self.assertEqual(
            group([replace(q, joint=False) for q in self.pair]), ((0,), (1,))
        )
        self.assertEqual(group(self.pair), ((0, 1),))
        self.assertEqual(group([self.pair[0], self.pair[0]]), ((0,), (1,)))

    def test_scope_isolation(self):
        for kwargs in (
            dict(host="other"),
            dict(task="different"),
            dict(subject="other"),
            dict(session_generation=2),
            dict(scope="limited"),
            dict(subject=""),
        ):
            q = replace(self.pair[1], binding=replace(self.auth, **kwargs))
            self.assertEqual(group([self.pair[0], q]), ((0,), (1,)))
        self.assertEqual(
            group([self.pair[0], replace(self.pair[1], account="y")]), ((0,), (1,))
        )

    def test_no_late_join_or_result_cache(self):
        result = []
        requests = self.pair.copy()

        def observe(d):
            requests.append(Demand("late", "x", self.auth, True))
            return dict(account=d.account, balance=20 + len(result))

        for _ in range(2):
            read_round(
                requests.copy() if not result else requests[-1:],
                lambda _: self.auth,
                observe,
                lambda idx, b: result.append((idx, b)),
            )
        self.assertEqual(result, [((0, 1), 20), ((0,), 21)])

    def test_revoked_or_unexpected_reply(self):
        sent = Mock()
        for value in (
            {"error": "unauthorized"},
            {"account": "other", "balance": 3},
            {"account": "x", "balance": True},
            None,
        ):
            with self.assertRaises(ValueError):
                read_round(self.pair, lambda _: self.auth, lambda _: value, sent)
        with self.assertRaises(PermissionError):
            read_round(
                self.pair, lambda _: self.auth, Mock(side_effect=PermissionError), sent
            )
        sent.assert_not_called()

    def test_login_change_while_reading(self):
        active = {"a": self.auth, "b": self.auth}

        def fetch(req):
            active["b"] = replace(self.auth, session_generation=2)
            return dict(account=req.account, balance=199)

        deliver = Mock()
        with self.assertRaises(PermissionError):
            read_round(self.pair, active.get, fetch, deliver)
        deliver.assert_not_called()

    def test_prior_success_never_answers_a_later_failure(self):
        deliver = Mock()
        fresh = Mock(side_effect=[{"account": "x", "balance": 0}, PermissionError()])
        read_round(self.pair, lambda _: self.auth, fresh, deliver)
        with self.assertRaises(PermissionError):
            read_round(self.pair, lambda _: self.auth, fresh, deliver)
        self.assertEqual(fresh.call_count, 2)
        deliver.assert_called_once_with((0, 1), 0)
