"""Replaying a recorded trace into a fresh world (exp_core.lab.rejudge)."""
import json
import tempfile
import unittest
from pathlib import Path

from exp_core.lab import rejudge
from exp_core.lab.harness import load_tasks
from exp_core.redaction import redact

R = rejudge.REDACTED


class Matching(unittest.TestCase):
    def test_a_redacted_value_matches_whatever_the_replay_holds(self):
        self.assertTrue(rejudge._same({"ok": True, "value": {"token": "abc", "n": 1}},
                                      {"ok": True, "value": {"token": R, "n": 1}}))
        self.assertFalse(rejudge._same({"ok": True, "value": {"token": "abc", "n": 2}},
                                       {"ok": True, "value": {"token": R, "n": 1}}))
        self.assertFalse(rejudge._same({"ok": True, "value": [1, 2]}, {"ok": True, "value": [1]}))

    def test_secrets_are_read_by_name_and_redacted_ones_skipped(self):
        found = rejudge._secrets([{"TravelAPI": {"access_token": "ABCD1234"}},
                                  {"steps": [{"arguments": {"access_token": R}}]}])
        self.assertEqual(found, {"access_token": {"ABCD1234"}})

    def test_account_passwords_come_from_a_listing_reply(self):
        reply = {"ok": True, "value": [{"account_name": "venmo", "password": "x1"}]}
        self.assertEqual(rejudge._account_passwords(reply), {"venmo": "x1"})
        self.assertEqual(rejudge._account_passwords({"ok": True, "value": {}}), {})


class Replay(unittest.TestCase):
    """A rebuilt BFCL task replays from a redacted trace (2026-12-12: none did)."""

    def test_a_signed_in_bfcl_write_with_a_redacted_token_replays(self):
        task = load_tasks()["recon-bfcl-176-combo"]
        calls = [("auth_login", {"app": "travel", "username": "user", "password": "pw-user"}),
                 ("book_flight", {"access_token": "ABCD1234", "card_id": "id_1234",
                                  "travel_date": "2026-12-15", "travel_from": "JFK",
                                  "travel_to": "LAX", "travel_class": "business"}),
                 ("book_flight", {"access_token": "wrong", "card_id": "id_1234",
                                  "travel_date": "2026-12-15", "travel_from": "JFK",
                                  "travel_to": "LAX", "travel_class": "business"})]
        from exp_core.lab.domains import make_world
        world, credentials, lines = make_world(task), None, []
        for index, (name, arguments) in enumerate(calls):
            payload = world.invoke(name, arguments, credentials=credentials)
            if name == "auth_login":
                credentials = {"travel": payload["value"]["session"]}
            request = {"params": {"name": "invoke", "arguments": redact(
                {"name": name, "arguments": arguments, "credentials": credentials})}}
            response = {"result": {"content": [{"text": json.dumps(redact(payload))}]}}
            lines.append({"kind": "mcp", "method": "tools/call", "request": request,
                          "response": response})
        with tempfile.TemporaryDirectory() as folder:
            trace = Path(folder) / "run.jsonl"
            trace.write_text("\n".join(json.dumps(line) for line in lines))
            _, _, diverged = rejudge.rebuild(str(trace), task)
        self.assertEqual(diverged, 0)


if __name__ == "__main__":
    unittest.main()
