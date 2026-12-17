"""Cache scope, scripted turn alignment, and virtual time regression tests."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, MagicMock

from exp_core import runner
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent
from related_work.merchant.answer_cache import classify, window


class TemporalQueries(TestCase):
    def test_clock_header_is_not_a_requested_time_window(self):
        prefix = "Today is Tuesday, June 1, 2027, 08:30. "
        self.assertEqual(classify(prefix + "Show my balance"), "volatile")
        self.assertEqual(classify(prefix + "What is a savings account?"), "static")
        self.assertEqual(window(prefix + "Payments yesterday", 86400),
                         window("Payments yesterday", 86400))
        self.assertEqual(classify("How many payments were made today?"), "relative")

    def test_implicit_live_state(self):
        for question in (
            "What is the balance?",
            "How much stock is there?",
            "What is the price of this item?",
            "Check my data usage",
        ):
            with self.subTest(question=question):
                self.assertEqual(classify(question), "volatile")

    def test_windows_and_definitions(self):
        for text, kind in (
            ("Balance yesterday", "relative"),
            ("Stock on 2026-01-20", "anchored"),
            ("What is a balance?", "static"),
            ("What is an exchange rate?", "static"),
        ):
            self.assertEqual(classify(text), kind)


class ScriptAlignment(TestCase):
    def test_cached_middle_turn_does_not_consume_next_script(self):
        gold = [{"steps": [], "answer": value} for value in ["first", "cached", "last"]]
        with patch("exp_core.lab.selfcheck.make_world"):
            agent = scripted_agent({"gold": gold})
        for i in (0, 2):
            response, _ = agent(None, "Conversation:\n[]", None, lab_turn=i)
            self.assertEqual(response["answer"], gold[i]["answer"])

    def test_interleaving_keeps_each_players_pending_result(self):
        gold = [
            {
                "steps": [[dict(name="lookup", arguments={}, **{"as": "value"})]],
                "answer": "{value}",
            }
            for _ in range(3)
        ]
        with patch("exp_core.lab.selfcheck.make_world"):
            agent = scripted_agent({"gold": gold, "parallel": [[0, 1, 2]]})
        for i in (0, 2):
            response, _ = agent(None, "Conversation:\n[]", None, lab_turn=i)
            self.assertFalse(response["done"])
        for i in (2, 0):
            context = "Conversation:\n" + json.dumps(
                [{"role": "tool", "content": json.dumps({"result": str(i)})}]
            )
            response, _ = agent(None, context, None, lab_turn=i)
            self.assertEqual(response["answer"], str(i))

    def test_final_hit_advances_world_once_and_does_not_run_the_model(self):
        # Force a stale answer at the very end. The final deposit must still
        # occur and the unchanged oracle must mark that answer wrong.
        task = load_tasks()["m2-contract-drift-repeated"]
        cache = MagicMock()
        cache.lookup.side_effect = [(None, {})] * 3 + [("checking 700", {})]
        cache.insert.return_value = True
        advances = []
        tool = runner.MCP.tool

        def send(client, name, args, control=False):
            r = tool(client, name, args, control)
            if name == "lab_advance":
                advances.append((args["turn"], args["step"], r["now"]))
            return r

        with (
            TemporaryDirectory() as d,
            patch("related_work.models.embedder"),
            patch("related_work.models.reranker"),
            patch("related_work.merchant.answer_cache.AnswerCache", return_value=cache),
            patch.object(runner.MCP, "tool", send),
            patch.object(runner, "generate", scripted_agent(task)),
        ):
            r = runner.run_task(
                "lab",
                task["id"],
                "scripted-reference",
                "rw_merchant",
                Path(d),
                case_split="diagnostic",
                max_steps=12,
                lab_options={"audit": True},
            )
        self.assertEqual(r["status"], "completed", r.get("error"))
        self.assertEqual([turn for turn, _, _ in advances], [0, 0, 0, 1, 1, 2, 2, 3])
        starts = [advances[i][-1] for i in [0, 3, 5, 7]]
        self.assertEqual([call.args[1] for call in cache.lookup.call_args_list], starts)
        self.assertEqual(
            [call.args[2] for call in cache.insert.call_args_list], starts[:3]
        )
        self.assertEqual(r["answer_cache_hits"], 1)
        self.assertFalse(r["task_success"])
        self.assertEqual(
            [c["check"] for c in r["oracle"]["checks"] if not c["ok"]],
            ["answer turn 3"],
        )
