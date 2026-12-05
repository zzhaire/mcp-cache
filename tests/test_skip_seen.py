"""``prefetch.skip_seen``: with an uncompacted conversation, a read an agent made
itself in an earlier turn is not fetched ahead for it again unless the
user asks to check again. In the Haiku validation runs of 2026-12-04 about
eight in ten reads fetched ahead in the handoff family were of this kind."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from exp_core import runner  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402
from ours.publication import asks_recheck  # noqa: E402
from test_review_fixes import run  # noqa: E402

HANDOFF = "recon-appworld-e3d6c94_2-gain_handoff"


class Recheck(unittest.TestCase):
    def test_requests_to_look_again(self):
        for text in ("Check again and tell me the current values: the balance.",
                     "What is the current value of the volume?",
                     "Give me the latest balance.", "Please recheck the order.",
                     "Re-check the contract date."):
            self.assertTrue(asks_recheck(text), text)

    def test_a_place_called_current_is_not_one(self):
        for text in ("What's left in the current directory including the hidden files?",
                     "For the report, tell me: the volume of my Spotify player.",
                     "Tell me: the date the contract of line L1002 ends."):
            self.assertFalse(asks_recheck(text), text)


class SkipSeen(unittest.TestCase):
    def test_unified_turns_it_on(self):
        self.assertTrue(resolve("unified")["prefetch"]["skip_seen"])

    def test_handoff_reads_already_got_are_not_fetched_again(self):
        row, _ = run(HANDOFF)
        with mock.patch.object(runner, "asks_recheck", lambda text: True):
            without, _ = run(HANDOFF)  # every message asks again: the rule never applies
        self.assertGreater(row["prefetch_skipped_seen"], 0)
        self.assertEqual(without["prefetch_skipped_seen"], 0)
        self.assertLess(row["prefetch_requests"], without["prefetch_requests"])
        # The scripted agent states as many expected answers either way.
        self.assertEqual(row["oracle"]["overlay"]["answers_ok"],
                         without["oracle"]["overlay"]["answers_ok"])

    def test_a_compacted_history_is_left_alone(self):
        row, _ = run("recon-appworld-e3d6c94_2-gain_revisit")
        self.assertEqual(row["prefetch_skipped_seen"], 0)


class OwnReadsShownEarlier(unittest.TestCase):
    """2026-12-04 review: with several agents and uncompacted histories, what an
    agent's own conversation shows was forgotten at every turn, so the block
    restated values it already had instead of pointing at them."""

    def test_an_agent_is_pointed_at_what_its_own_conversation_shows(self):
        _, contexts = run(HANDOFF)
        blocks = [context.rsplit("Reads the host still holds", 1)[1] for context in contexts
                  if "Reads the host still holds" in context]
        self.assertTrue(any('shown_earlier\\":true' in block for block in blocks))


if __name__ == "__main__":
    unittest.main()
