"""A server's data can change between two user turns without the host seeing it.
With ``ttl.renew_reasked`` a slow-class result of an earlier turn that the new
message asks about again is no longer vouched for; the rest stays held."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.scheduler import Scheduler  # noqa: E402
from exp_core.scheduler_policy import resolve  # noqa: E402
from ours.publication import _mentioned, clauses, reasked  # noqa: E402

PLAYS = {"server": "lab", "app": "music", "tool": "show_song", "principal": None,
         "fresh_class": "slow", "reads": ["music/song"], "affects": []}
GENRES = dict(PLAYS, tool="list_genres", fresh_class="static", reads=["music/genre"])


def identity(name, arguments):
    return json.dumps(["S", name, arguments], sort_keys=True)


class Mentioned(unittest.TestCase):
    def test_whole_numbers_count_as_words(self):
        self.assertTrue(_mentioned({"song_id": 6}, "How many times has song 6 been played?"))
        self.assertTrue(_mentioned({"user": "alice", "id": 12}, "alice's order 12"))

    def test_a_number_inside_another_does_not(self):
        self.assertFalse(_mentioned({"song_id": 6}, "song 16 and track 6.5"))

    def test_other_argument_kinds_and_no_arguments_name_nothing(self):
        self.assertFalse(_mentioned({"flag": True}, "true"))
        self.assertFalse(_mentioned({"song_id": 6, "tags": ["a"]}, "song 6 a"))
        self.assertFalse(_mentioned({}, "anything"))


class Reasked(unittest.TestCase):
    HISTORY = {
        "a": {"name": "show_song", "arguments": {"song_id": 6}, "asked": 1,
              "asked_with": clauses("How many times song 6 has been played?")},
        "b": {"name": "show_song", "arguments": {"song_id": 7}, "asked": 1,
              "asked_with": clauses("Which released song in my library is the newest?")},
        "c": {"name": "show_song", "arguments": {"song_id": 6}, "asked": 2,
              "asked_with": []},
    }

    def test_only_earlier_turns_the_message_asks_about_again(self):
        text = "Check again: how many times song 6 has been played."
        self.assertEqual(reasked(self.HISTORY, text, turn=2), ["a"])

    def test_a_repeated_part_of_the_question_counts(self):
        self.assertEqual(reasked(self.HISTORY, "Look again: which released song in my library is the newest?",
                                 turn=2), ["b"])


class PublicationRecheck(unittest.TestCase):
    def test_short_zero_argument_read_is_renewed_only_on_explicit_recheck(self):
        history = {"balance": {"arguments": {}, "asked": 1,
                               "asked_with": clauses("Tell me: my Venmo balance.")}}
        self.assertEqual(reasked(history, "Check again: my Venmo balance.", 2), ["balance"])
        self.assertEqual(reasked(history, "Tell me: my Venmo balance.", 2), [])

    def test_skipped_read_has_no_recent_question_but_can_still_be_published(self):
        history = {"account": {"arguments": {}, "asked": 1, "asked_with": []},
                   "other": {"arguments": {"song_id": 7}, "asked": 1},
                   "fresh": {"arguments": {}, "asked": 3}}
        self.assertEqual(reasked(history, "Check again: my account balance.", 3), ["account"])


class Renew(unittest.TestCase):
    def setUp(self):
        self.runtime = Scheduler(resolve("unified"), clock=lambda: 0.0)
        self.calls = []

        def read(name, arguments, meta):
            def fetch():
                self.calls.append(name)
                return {"value": len(self.calls)}
            return self.runtime.call(name, arguments, fetch, readonly=True, scope="S",
                                     meta=meta)
        self.read = read

    def test_a_renewed_slow_read_goes_to_the_server_and_the_rest_stays(self):
        self.read("show_song", {"song_id": 6}, PLAYS)
        self.read("show_song", {"song_id": 7}, PLAYS)
        self.read("list_genres", {}, GENRES)
        self.runtime.end_turn()
        renewed = self.runtime.renew([identity("show_song", {"song_id": 6}),
                                      identity("list_genres", {})])
        self.assertEqual(renewed, 1)  # the static read is kept
        self.assertEqual(self.runtime.stats["renewed_entries"], 1)
        self.assertFalse(self.runtime.valid_read(identity("show_song", {"song_id": 6}))[0])
        self.assertTrue(self.runtime.valid_read(identity("show_song", {"song_id": 7}))[0])
        self.assertTrue(self.runtime.valid_read(identity("list_genres", {}))[0])
        self.read("show_song", {"song_id": 6}, PLAYS)
        self.assertEqual(self.calls, ["show_song", "show_song", "list_genres", "show_song"])

    def test_renewing_what_is_not_held_does_nothing(self):
        self.assertEqual(self.runtime.renew([identity("show_song", {"song_id": 1})]), 0)


if __name__ == "__main__":
    unittest.main()


class RenewOnRecheck(unittest.TestCase):
    """``renew_reasked: "recheck"`` renews only in a turn that asks to look again."""

    def test_preset_resolves_and_unified_is_unchanged(self):
        self.assertEqual(resolve("unified_recheck")["ttl"]["renew_reasked"], "recheck")
        self.assertIs(resolve("unified")["ttl"]["renew_reasked"], True)

    def test_the_overlay_recheck_turn_counts_and_a_plain_reask_does_not(self):
        from ours.publication import asks_recheck
        self.assertTrue(asks_recheck("Check again and tell me the current values: x."))
        self.assertFalse(asks_recheck("For the report, tell me: how many times song 2 has been played."))
