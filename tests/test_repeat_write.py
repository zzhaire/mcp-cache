"""A write the agent sends again after it succeeded in the same turn
(recovery.repeat_write). Found in a real run: three payment requests made at
one step and all three made again at the next (results/recon-gain-unified-rerun,
ded785). A fresh operation id is made for every call, so the operation record
alone did not catch it."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.runtime import AccessFailure  # noqa: E402
from exp_core.scheduler import Scheduler  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402

PAY = {"server": "lab", "app": "pay", "tool": "pay", "principal": None, "affects": ["pay/requests"]}
CD = {"server": "fs", "app": "fs", "tool": "cd", "principal": None, "affects": ["fs/cwd"]}


class Repeat(unittest.TestCase):
    def setUp(self):
        self.runtime = Scheduler(resolve("unified"), clock=lambda: 0.0)
        self.sent = []
        self.ids = 0

    def write(self, name, arguments, meta=PAY):
        self.ids += 1

        def fetch():
            self.sent.append((name, arguments))
            return {"id": len(self.sent)}
        return self.runtime.call(name, arguments, fetch, operation_id=f"op{self.ids}",
                                 scope="S", meta=meta)

    def test_a_batch_made_again_at_the_next_step_is_held_once(self):
        people = [{"to": "a", "amount": 19}, {"to": "b", "amount": 20}, {"to": "c", "amount": 39}]
        self.runtime.advance_step()
        for args in people:
            self.write("pay", args)
        self.runtime.advance_step()
        for args in people:
            with self.assertRaises(AccessFailure) as held:
                self.write("pay", args)
            self.assertEqual(held.exception.code, "already_done_this_turn")
            self.assertEqual(held.exception.outcome, "not_executed")
            self.assertIn("returned", held.exception.detail)
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(self.runtime.stats["M4_repeat_holds"], 3)
        # Told once, the agent sends it again: that is its decision.
        self.runtime.advance_step()
        self.write("pay", people[0])
        self.assertEqual(len(self.sent), 4)

    def test_the_same_write_twice_in_one_batch_is_sent(self):
        self.runtime.advance_step()
        self.write("pay", {"to": "a", "amount": 5})
        self.write("pay", {"to": "a", "amount": 5})
        self.assertEqual(len(self.sent), 2)

    def test_another_write_in_between_lets_it_through(self):
        # cd a; cd ..; cd a: the second "cd a" is a new move, not a repeat.
        for args in ({"folder": "a"}, {"folder": ".."}, {"folder": "a"}):
            self.runtime.advance_step()
            self.write("cd", args, CD)
        self.assertEqual(len(self.sent), 3)

    def test_a_new_turn_starts_afresh(self):
        self.runtime.advance_step()
        self.write("pay", {"to": "a", "amount": 5})
        self.runtime.end_turn()
        self.runtime.advance_step()
        self.write("pay", {"to": "a", "amount": 5})
        self.assertEqual(len(self.sent), 2)

    def test_a_failed_write_is_not_held(self):
        self.runtime.advance_step()

        def refuse():
            raise AccessFailure("busy", retryable=True, outcome="not_executed")
        with self.assertRaises(AccessFailure):
            self.runtime.call("pay", {"to": "a"}, refuse, operation_id="x", scope="S", meta=PAY)
        self.runtime.advance_step()
        self.write("pay", {"to": "a"})
        self.assertEqual(len(self.sent), 1)

    def test_off_unless_the_policy_asks(self):
        runtime = Scheduler(resolve("fixed_rules"), clock=lambda: 0.0)
        sent = []
        for step in range(2):
            runtime.advance_step()
            runtime.call("pay", {"to": "a"}, lambda: sent.append(1) or {"ok": 1},
                         operation_id=f"o{step}", scope="S", meta=PAY)
        self.assertEqual(len(sent), 2)


if __name__ == "__main__":
    unittest.main()
