"""Two-stage tool disclosure: what the preamble says and what asking costs."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.policies import make_policy  # noqa: E402
from ours.disclosure import (EXPAND, disclose, expand_result,  # noqa: E402
                             sections, signature, signature_result)

TOOLS = [
    {"name": "enable_roaming", "description": "Turn roaming on for a line.",
     "parameters": {"line": {"type": "string"}}},
    {"name": "get_data_usage", "description": "Data used this cycle, in MB.",
     "parameters": {"line": {"type": "string"}}},
    {"name": "auth_login", "description": "Sign in to an app.",
     "parameters": {"app": {"type": "string"}}},
]


class Disclosure(unittest.TestCase):
    def test_every_tool_is_discoverable_by_name_from_the_first_turn(self):
        # The rule relevance filtering broke: a tool the user's words do not
        # name must still be findable. Nothing is hidden here, only deferred.
        body = sections(TOOLS, set())
        self.assertEqual(sorted(body["by_name_only"]),
                         ["auth_login", "enable_roaming", "get_data_usage"])
        # ... and the only thing shown in full is the way to ask for more.
        self.assertEqual([tool["name"] for tool in body["in_full"]], [EXPAND])

    def test_the_index_is_a_fraction_of_a_real_sized_listing(self):
        # A real case lists 57 tools (~29 KB); the saving comes from the
        # descriptions and parameters, so it needs a catalog worth deferring.
        many = TOOLS + [
            {"name": f"archive_lookup_{index:02d}",
             "description": "Look up an archived record by id.",
             "parameters": {"record_id": {"type": "string"}}}
            for index in range(40)]
        full = len(json.dumps(many))
        _, index = disclose(many, set())
        self.assertLess(index, full / 3)
        _, everything = disclose(many, {tool["name"] for tool in many})
        # Expanding the whole catalog costs more than just sending it: the
        # index pays off only while the agent needs part of it.
        self.assertGreater(everything, full)

    def test_a_tiny_catalog_is_not_worth_deferring(self):
        # Three tools: the instructions and the expansion tool cost more than
        # the listing. Worth knowing before this is switched on anywhere.
        _, index = disclose(TOOLS, set())
        self.assertGreater(index, len(json.dumps(TOOLS)))

    def test_expanding_moves_a_tool_into_full_and_keeps_it_there(self):
        expanded = set()
        result = expand_result(TOOLS, expanded, ["enable_roaming"])
        self.assertEqual(result["expanded"], [signature(TOOLS, "enable_roaming")])
        self.assertEqual(expanded, {"enable_roaming"})
        body = sections(TOOLS, expanded)
        self.assertIn("enable_roaming", [tool["name"] for tool in body["in_full"]])
        self.assertNotIn("enable_roaming", body["by_name_only"])

    def test_expanding_several_at_once_and_an_unknown_name(self):
        expanded = set()
        result = expand_result(TOOLS, expanded, ["get_data_usage", "no_such_tool"])
        self.assertEqual([tool["name"] for tool in result["expanded"]],
                         ["get_data_usage"])
        self.assertEqual(result["unknown"], ["no_such_tool"])
        self.assertEqual(expanded, {"get_data_usage"})

    def test_a_malformed_ask_is_an_error_and_expands_nothing(self):
        expanded = set()
        self.assertIn("error", expand_result(TOOLS, expanded, "enable_roaming"))
        self.assertEqual(expanded, set())

    def test_calling_a_tool_too_early_returns_its_signature_and_runs_nothing(self):
        # The guess costs the step it would have cost to ask, not the task.
        expanded = set()
        result = signature_result(TOOLS, expanded, "enable_roaming")
        self.assertIn("was not in full yet", result["error"])
        self.assertEqual(result["expanded"], [signature(TOOLS, "enable_roaming")])
        self.assertEqual(expanded, {"enable_roaming"})


class Policy(unittest.TestCase):
    def test_full_disclosure_is_the_default_for_every_arm(self):
        # The frozen arms must keep their byte-identical preamble.
        policy = make_policy("bare", "baseline", "", ("M1", "M2", "M3", "M4"))
        self.assertEqual(policy["catalog_disclosure"], "full")

    def test_two_stage_is_opt_in(self):
        policy = make_policy("ours", "本文方法", "", ())
        policy.update(json.loads(
            (ROOT / "configs/experiments/exp1-ours-twostage.json").read_text(
                encoding="utf-8")))
        self.assertEqual(policy["catalog_disclosure"], "two_stage")
        self.assertEqual(policy["scheduler"], "unified_team")


if __name__ == "__main__":
    unittest.main()


class WarmStart(unittest.TestCase):
    def test_the_turn_s_own_words_expand_what_they_point_at(self):
        from ours.disclosure import warm
        expanded = warm(TOOLS, "How much data have I used this cycle?", set())
        self.assertIn("get_data_usage", expanded)
        self.assertNotIn("enable_roaming", expanded)

    def test_what_the_words_miss_is_still_listed_by_name(self):
        # The rule's mistakes must cost a step, never the task: this is the
        # whole reason the relevance rule is allowed back in here.
        from ours.disclosure import warm
        expanded = warm(TOOLS, "My data is not working", set())
        self.assertNotIn("enable_roaming", expanded)
        self.assertIn("enable_roaming", sections(TOOLS, expanded)["by_name_only"])


class PureFiltering(unittest.TestCase):
    def test_it_keeps_what_the_turn_points_at_and_the_sign_in_tools(self):
        from ours.disclosure import filtered
        shown, how = filtered(TOOLS, "How much data have I used?", set())
        self.assertEqual(sorted(tool["name"] for tool in shown),
                         ["auth_login", "get_data_usage"])
        self.assertNotIn("in_full", how)

    def test_a_tool_already_called_stays_listed(self):
        from ours.disclosure import filtered
        shown, _ = filtered(TOOLS, "And now?", {"enable_roaming"})
        self.assertIn("enable_roaming", [tool["name"] for tool in shown])

    def test_a_turn_that_matches_nothing_falls_back_to_the_whole_catalog(self):
        # Better a full listing than an agent holding auth tools alone.
        from ours.disclosure import filtered
        shown, how = filtered(TOOLS, "ok, go on", set())
        self.assertEqual(len(shown), len(TOOLS))
        self.assertEqual(how, "Available tools:\n")

    def test_it_offers_no_way_to_ask_for_more(self):
        # The point of this variant: it cannot spend a step on asking.
        from ours.disclosure import filtered
        shown, how = filtered(TOOLS, "data usage", set())
        self.assertNotIn(EXPAND, [tool["name"] for tool in shown])
        self.assertNotIn(EXPAND, how)
