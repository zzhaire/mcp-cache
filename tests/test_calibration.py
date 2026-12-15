import unittest

from exp_core.lab.judge import (judge, judge_overlay, outcome, rescore_overlay,
                                calibrated_inputs, probe_status)


class Scoring(unittest.TestCase):
    def test_write_equivalence_is_numeric_not_string_or_bool(self):
        def pay(amount, who="alice"):
            return {"tool": "pay", "arguments": {"to": who, "amount": amount}}
        expected = {"write_log": [pay(1)]}
        for actual, ok in [([pay(1.0)], True), ([pay(True)], False), ([pay("1")], False),
                           ([pay(2)], False), ([pay(1, "bob")], False), ([], False),
                           ([pay(1), pay(1.0)], False)]:
            oracle = judge(expected, {}, actual, [])
            oracle["overlay"] = {"verdict": "pass", "answers": 1, "checks": [
                {"check": "answer turn 0 balance", "status": "ok"}]}
            self.assertEqual(oracle["success"], ok)
            self.assertEqual(outcome(oracle)["passed"], ok)

    def test_state_and_untested_fault_cannot_hide_behind_answer_score(self):
        for verdict in ("fail", "review", "pass"):
            oracle = {"verdict": verdict, "checks": [{"check": "final state", "status":verdict}],
                      "overlay": {"verdict":"pass", "answers":1,
                                  "checks":[{"check":"answer turn 0 x","status":"ok"}]}}
            self.assertEqual(outcome(oracle)["passed"], verdict == "pass")
            oracle["overlay"]["verdict"] = "untested"
            self.assertFalse(outcome(oracle)["passed"])

    def test_only_incidental_bookkeeping_is_ignored(self):
        done = {"tool": "supervisor__complete_task", "arguments":{"status":"success"}}
        expected = {"write_log": [done], "final_state": {"supervisor":{"Task":"closed","other":2}}}
        inputs = calibrated_inputs({"domain":"appworld", "expected":expected},
                                   {"supervisor":{"Task":"open","other":2}}, [])
        self.assertTrue(judge(*inputs, [])["success"])
        self.assertEqual(expected["write_log"], [done])
        inputs = calibrated_inputs({"domain":"appworld", "expected":expected},
                                   {"supervisor":{"Task":"open","other":3}}, [])
        self.assertFalse(judge(*inputs, [])["success"])

    def test_units_and_identifiers(self):
        for text, label, value, status in [
            ("Used: 15.1GB", "used", 15.1, "ok"),
            ("duration 206s", "song 160 seconds", 206, "ok"),
            ("duration 206ms", "song 160 seconds", 206, "fail"),
            ("Used: 15.1MB", "used", 15.1, "fail"),
            ("id_206s", "seconds", 206, "fail"),
            ("L1001 plan: P1002; L1002 plan: P1001", "L1001 plan", "P1001", "fail"),
            ("contract 31 Dec 2026", "contract", "2026-12-31", "ok")]:
            self.assertEqual(probe_status(text, label, value), status, text)

    def test_online_and_rescored_bool_match(self):
        self.assertEqual(probe_status("L1001 roaming: True; bar: 5G | enabled",
                                      "L1001 roaming", True), "ok")
        task = {"overlay":{"probes":[{"turn":0,"label":"L1001 roaming"}]}}
        for text in ["L1001 roaming: enabled", "L1001 roaming: disabled", "L1002 roaming: True"]:
            direct = judge_overlay(task, {0:True}, [], [], {}, [text])
            self.assertEqual(rescore_overlay(direct, [text]), direct)

    def test_same_turn_numeric_values_must_belong_to_the_right_accounts(self):
        probes = [{"turn": 0, "label": key} for key in ("checking", "savings")]
        task = {"overlay": {"probes": probes}}
        expected = {"answers": [{"turn": 0, "contains": [n], "labels": {str(n): p["label"]}}
                                for n, p in zip([5, 9], probes)]}
        for text, verdict in [("checking 5, savings 9", "pass"),
                              ("checking 9, savings 5", "fail"), ("5 and 9", "review")]:
            overlay = judge_overlay(task, {0: 5, 1: 9}, [], [], {}, [text])
            self.assertEqual(overlay["verdict"], verdict)
            self.assertEqual(rescore_overlay(overlay, [text]), overlay)
            self.assertEqual(judge(expected, {}, [], [text], rebuilt=True)["verdict"], verdict)
        self.assertEqual(probe_status("song 160 seconds: 44", "song 160 seconds", 160), "fail")

    def test_delivery_and_budget_override_a_pass(self):
        ok = {"verdict": "pass", "success": True}
        self.assertFalse(outcome(ok, exhausted=True)["passed"])
        for delivery in ({"stale": [{"kind": "stale"}]}, {"after_revocation": 1},
                         {"check_failed": 1}, {"stale_references": 1}):
            self.assertFalse(outcome(ok, delivery=delivery)["passed"])
        self.assertTrue(outcome(ok, delivery={"delivered_reads": 1, "stale": []})["passed"])

    def test_login_exemption_does_not_cover_account_switches_or_required_login(self):
        def login(name):
            return {"tool": "ticket_login", "arguments": {"username": name}}
        expected = {"final_state": {"TicketAPI": {"current_user": None}}, "write_log": []}
        task = {"domain": "bfcl", "users": {"user": "pw"}, "expected": expected}
        state = {"TicketAPI": {"current_user": "user"}}
        for writes, ok in [([login("user")] * 2, True), ([login("other"), login("user")], False)]:
            self.assertEqual(judge(*calibrated_inputs(task, state, writes), [])["success"], ok)
        expected["write_log"] = [login("user")]
        self.assertFalse(judge(*calibrated_inputs(task, state, []), [])["success"])

    def test_rejudge_does_not_apply_a_new_task_to_old_answers(self):
        import json
        import tempfile
        from pathlib import Path
        from exp_core.lab.rejudge import rejudge
        with tempfile.TemporaryDirectory() as root:
            Path(root, "run.result.json").write_text(json.dumps({
                "dataset": "lab", "task_id": "a", "method": "bare", "task_sha256": "old",
                "status": "completed", "task_success": True}))
            row, = rejudge(root, {"a": {"id": "a"}})
            self.assertEqual(row["verdict"], "task_changed")
            self.assertIsNone(row["score"])
            self.assertTrue(row["was"])


class TokenAccounting(unittest.TestCase):
    def test_each_model_process_needs_one_usage_even_during_retries(self):
        from exp_core.model import input_accounting
        event = {"type": "turn.completed", "usage": {"input_tokens": 900, "output_tokens": 56,
                                                       "cached_input_tokens": 870}}
        first = {"events": [event]}
        self.assertEqual(input_accounting([first, first])["prompt_tokens"], 1800)
        for second in ([], [event, event], [{"type": "turn.completed", "usage": {}}],
                       [{"type": "turn.completed", "usage": {"input_tokens": 0}}]):
            report = input_accounting([first, {"events": second}])
            self.assertIsNone(report["prompt_tokens"])
            self.assertEqual(report["usage_unknown_attempts"], 1)

    def test_claude_missing_usage_does_not_become_cache_only_input(self):
        from exp_core.model import input_accounting, normalize_claude
        events, _, _ = normalize_claude([{"type": "result", "usage": {"cache_read_input_tokens": 4}}])
        self.assertIsNone(input_accounting([{"events": events}])["prompt_tokens"])


class ReferenceControls(unittest.TestCase):
    def test_main_v6_literal_answers_and_corrupted_values(self):
        """Deterministic parser checks, not a measure of human agreement."""
        import json
        from exp_core.lab.harness import load_tasks
        from exp_core.settings import DATA

        tasks = load_tasks()
        count = 0
        for case in json.loads((DATA / "main-v6-cases.json").read_text())["cases"]:
            task = tasks[case["task_id"]]
            rules = task["expected"].get("answers", [])
            if not rules:
                continue
            answers = [""] * len(task["turns"])
            for rule in rules:
                value, = rule["contains"]
                label = rule.get("labels", {}).get(str(value), "")
                answers[rule["turn"]] += f"{label}: {value}; "
                wrong = "unavailable"
                if str(value) in ("True", "False"):
                    wrong = str(value) != "True"
                elif isinstance(value, (int, float)):
                    wrong = value + 1
                result = judge({"answers": [dict(rule, turn=0)]}, {}, [],
                               [f"{label}: {wrong}"], rebuilt=True)
                self.assertEqual(result["verdict"], "fail", (task["id"], label))
                count += 1
            result = judge({"answers": rules}, {}, [], answers, rebuilt=True)
            self.assertEqual(result["verdict"], "pass", task["id"])
        self.assertGreater(count, 0)
