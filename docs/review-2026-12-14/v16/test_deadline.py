"""Test expiry refusal at the transport boundary and all bypasses."""

import unittest
from types import SimpleNamespace
from collections import Counter
from deadline import attach, AccessFailure


class TestDeadline(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.ttl = 5
        self.sent = []
        self.stats = Counter()
        self.subject = "shop+alice"
        self.rt = SimpleNamespace(
            clock=lambda: self.now,
            supports_meta=True,
            refreshers={"shop": True},
            policy={"recovery": {"auth": "refresh_then_retry_once"}},
        )

        def send(name, args, key=None):
            self.sent.append((name, key))
            if name == "auth_login":
                return dict(
                    ok=True,
                    value=dict(app="shop", session=object_token()),
                    credential_contract=dict(
                        subject="shop+alice", valid_for_seconds=self.ttl
                    ),
                )
            return dict(ok=True)

        def object_token():
            return "".join(["opaque", str(len(self.sent))])

        self.host = SimpleNamespace(
            dataset="lab",
            runtime=self.rt,
            invoke=send,
            invoke_keyed=send,
            tokens={},
            subject_of=lambda n: self.subject,
            lab_contract={
                k: dict(principal="shop", app="shop", kind=k) for k in ("read", "write")
            },
        )
        attach(self.host, self.stats)
        self.login()

    def login(self):
        r = self.host.invoke("auth_login", dict(app="shop", username="alice"))
        self.host.tokens["shop"] = r["value"]["session"]

    def test_boundary(self):
        self.now = 4
        self.host.invoke("read", {})
        self.now = 5
        with self.assertRaises(AccessFailure) as err:
            self.host.invoke("read", {})
        self.assertEqual(err.exception.outcome, "not_executed")
        self.assertEqual(len(self.sent), 2)
        self.login()
        self.host.invoke("read", {})
        self.assertEqual(self.stats["expired"], 1)

    def test_keyed(self):
        self.now = 6
        with self.assertRaises(AccessFailure):
            self.host.invoke_keyed("write", {}, "op")
        self.login()
        self.host.invoke_keyed("write", {}, "op")
        self.assertEqual([x for x in self.sent if x[0] == "write"], [("write", "op")])

    def test_no_deadline(self):
        for v in (None, 0, -1, True, float("nan"), float("inf")):
            self.ttl = v
            self.login()
            self.now += 100
            self.host.invoke("read", {})
        self.assertFalse(self.stats)

    def test_session_changed(self):
        self.now = 5
        self.host.tokens["shop"] = "different"
        self.host.invoke("read", {})
        self.login()
        self.now += 10
        self.subject = "shop+bob"
        self.host.invoke("read", {})
        self.assertFalse(self.stats)

    def test_logout(self):
        self.host.invoke("auth_logout", {"app": "shop"})
        self.now = 10
        self.host.invoke("read", {})
        self.assertFalse(self.stats)

    def test_no_refresh_authority(self):
        self.rt.refreshers.clear()
        self.now = 10
        self.host.invoke("read", {})
        self.assertFalse(self.stats)

    def test_public(self):
        self.now = 10
        self.host.invoke("public", {})
        self.assertFalse(self.stats)


if __name__ == "__main__":
    unittest.main()
