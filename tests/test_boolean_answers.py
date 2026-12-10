"""A boolean added question is judged by the state bound to its own entity.

The telecom probes ask whether roaming is on for one line. The value the
server holds is ``True``/``False``, which no answer quotes symbol for symbol,
so the literal comparison marked right answers wrong: on the four-arm
disclosure runs the offline recheck found 54-58 such items per arm. These
tests pin the reading, and pin that an answer binding nothing is kept apart as
``review`` instead of counting as either right or wrong.
"""
import unittest

from exp_core.lab.judge import bound_booleans, judge_overlay


TABLE = """Here is the account:

| Line | Plan | Roaming |
|---|---|---|
| L1001 | plan_basic | Enabled |
| L1002 | plan_plus | Off |
"""


class BoundBooleans(unittest.TestCase):
    def test_words_for_true_and_false(self):
        for text in ("L1001 roaming is enabled.", "- L1001: roaming on",
                     "L1001 roaming: yes", "L1001 — data roaming is active."):
            self.assertEqual(bound_booleans(text, "L1001 roaming"), {True}, text)
        for text in ("L1001 roaming is disabled.", "- L1001: roaming off",
                     "L1001 roaming: not enabled", "L1001 data roaming is inactive."):
            self.assertEqual(bound_booleans(text, "L1001 roaming"), {False}, text)

    def test_table_column_binds_each_row_to_its_own_line(self):
        self.assertEqual(bound_booleans(TABLE, "L1001 roaming"), {True})
        self.assertEqual(bound_booleans(TABLE, "L1002 roaming"), {False})

    def test_unbound_or_conflicting_states_are_not_a_single_value(self):
        # No entity: the answer never says which line this is about.
        self.assertEqual(bound_booleans("Roaming is enabled.", "L1001 roaming"), set())
        # Two lines on one line of text: the state binds to neither on its own.
        self.assertEqual(
            bound_booleans("L1001 and L1002: roaming enabled", "L1001 roaming"), set())
        # Another line's row says the opposite; L1003 is not in the answer.
        self.assertEqual(bound_booleans(TABLE, "L1003 roaming"), set())
        self.assertEqual(
            bound_booleans("L1001 roaming is enabled.\nL1001 roaming is off.",
                           "L1001 roaming"), {True, False})

    def test_one_value_per_clause_on_a_single_line(self):
        # The reference and scripted agents answer every probe of a turn on one
        # line, "label: value" joined by "; ".
        line = "L1001 roaming: True; L1002 roaming: False; contract: 2027-01-31"
        self.assertEqual(bound_booleans(line, "L1001 roaming"), {True})
        self.assertEqual(bound_booleans(line, "L1002 roaming"), {False})
        self.assertEqual(bound_booleans(line, "L1003 roaming"), set())

    def test_the_literal_value_still_reads(self):
        self.assertEqual(bound_booleans("L1001 roaming: True", "L1001 roaming"), {True})
        self.assertEqual(bound_booleans("L1001 roaming: False", "L1001 roaming"), {False})


def overlay(label, turn=1):
    return {"overlay": {"probes": [{"turn": turn, "label": label}]}, "expected": {}}


def verdict(answer, truth, label="L1001 roaming"):
    return judge_overlay(overlay(label), {0: truth}, [], [], {}, ["", answer])


class OverlayVerdict(unittest.TestCase):
    def test_a_word_answer_is_right_and_the_opposite_is_wrong(self):
        right = verdict("L1001 roaming is enabled.", True)
        self.assertEqual([c["status"] for c in right["checks"] if c["check"].startswith("answer")],
                         ["ok"])
        self.assertEqual((right["answers_ok"], right["answers"], right["answers_review"]),
                         (1, 1, 0))
        wrong = verdict("L1001 roaming is enabled.", False)
        self.assertEqual(wrong["verdict"], "fail")
        self.assertEqual((wrong["answers_ok"], wrong["answers_review"]), (0, 0))

    def test_an_answer_that_binds_nothing_is_review_not_wrong(self):
        held = verdict("Roaming is enabled for the account.", True)
        self.assertEqual(held["verdict"], "review")
        self.assertFalse(held["success"])
        self.assertEqual((held["answers_ok"], held["answers_review"], held["answers"]),
                         (0, 1, 1))

    def test_non_boolean_probes_keep_the_literal_reading(self):
        row = judge_overlay(overlay("used"), {0: 15.1}, [], [], {},
                            ["", "used: 15.100000000000001 GB"])
        self.assertEqual(row["verdict"], "pass")


if __name__ == "__main__":
    unittest.main()
