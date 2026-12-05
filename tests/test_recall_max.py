"""``prefetch.recall_max``: with an uncompacted conversation, reads chosen ahead
only because the message repeats an earlier one are fetched when nothing is
named, and at most this many. In reference replays of 2026-12-04 a handoff
message that restated the whole task chose many such reads; about seven in
ten went unused."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from exp_core import runner  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402
from ours.publication import choose_prefetch, clauses  # noqa: E402
from test_review_fixes import run  # noqa: E402

HANDOFF = "recon-appworld-e3d6c94_2-gain_handoff"
REVISIT = "recon-appworld-e3d6c94_2-gain_revisit"


def history():
    return {
        "a": {"name": "balance", "arguments": {"account": "savings"}, "asked": 0,
              "fetched": None, "asked_with": ()},
        "b": {"name": "rate", "arguments": {"code": "EUR"}, "asked": 0,
              "fetched": None, "asked_with": clauses("Tell me the current euro exchange rate.")},
        "c": {"name": "volume", "arguments": {"player": "p7"}, "asked": 0,
              "fetched": None, "asked_with": clauses("Report the kitchen speaker volume level.")},
    }


class Choose(unittest.TestCase):
    def pick(self, text, recall_limit):
        return choose_prefetch(history(), text, 1, lambda key: False, 3,
                               follow=False, recall_limit=recall_limit)

    def test_without_a_limit_repeats_count_like_names(self):
        text = "Tell me the current euro exchange rate. Report the kitchen speaker volume level for savings."
        self.assertEqual(set(self.pick(text, None)), {"a", "b", "c"})

    def test_a_named_read_leaves_out_the_repeats(self):
        text = "Tell me the current euro exchange rate. Report the kitchen speaker volume level for savings."
        self.assertEqual(self.pick(text, 1), ["a"])

    def test_without_a_name_one_repeat_at_most(self):
        text = "Tell me the current euro exchange rate. Report the kitchen speaker volume level."
        self.assertEqual(len(self.pick(text, 1)), 1)
        self.assertEqual(self.pick(text, 0), [])


class Unified(unittest.TestCase):
    def test_unified_turns_it_on(self):
        self.assertEqual(resolve("unified")["prefetch"]["recall_max"], 1)

    def test_handoff_reads_fewer_ahead(self):
        row, _ = run(HANDOFF)
        real = runner.choose_prefetch

        def unlimited(*args, **kwargs):
            kwargs["recall_limit"] = None
            return real(*args, **kwargs)

        with mock.patch.object(runner, "choose_prefetch", unlimited):
            without, _ = run(HANDOFF)
        self.assertLess(row["prefetch_requests"], without["prefetch_requests"])
        self.assertEqual(row["oracle"]["overlay"]["answers_ok"],
                         without["oracle"]["overlay"]["answers_ok"])

    def test_a_compacted_history_is_left_alone(self):
        seen = []
        real = runner.choose_prefetch

        def spy(*args, **kwargs):
            seen.append(kwargs.get("recall_limit"))
            return real(*args, **kwargs)

        run(REVISIT, spy=spy)
        self.assertTrue(seen)
        self.assertTrue(all(limit is None for limit in seen))


if __name__ == "__main__":
    unittest.main()
