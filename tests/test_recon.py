"""Public benchmarks rebuilt on the lab server layer."""
import collections
import copy
import json
import unittest

from data.lab_expect import BARE
from data.recon import bfcl as recon_bfcl
from data.recon.overlays import _group_plans, _retry, _team_plans, probe_turn, team_turn
from exp_core import runner
from exp_core.lab.domains import DomainWorld, make_world
from exp_core.lab.harness import load_tasks, run_gold
from exp_core.lab.world import LabWorld
from exp_core.settings import APPWORLD_ROOT, DATA

ENTRIES = json.loads((DATA / "bfcl-tasks.json").read_text())
ORACLE = json.loads((DATA / "bfcl-oracle.json").read_text())
OURS = runner.resolve_policy("ours", {"scheduler": "default"})


def base(index=0, **extra):
    entry = ENTRIES[index]
    task = recon_bfcl.base_task(entry, ORACLE[entry["id"]]["ground_truth"])
    return {**task, "family": "base", "events": [], "faults": [], "expected": {}, **extra}


def sign_in(world, apps):
    tokens = {}
    for app in apps:
        reply = world.invoke("auth_login", {"app": app, "username": "user",
                                            "password": "pw-user"}, credentials=tokens)
        tokens[app] = reply["value"]["session"]
    return tokens


class Worlds(unittest.TestCase):
    def test_a_task_without_a_domain_runs_in_the_built_in_world(self):
        task = next(iter(load_tasks().values()))
        world = make_world(task)
        self.assertIs(type(world), LabWorld)
        self.assertIn("bank_transfer", world.tools)

    def test_a_bfcl_task_exposes_the_original_tools_behind_the_server_layer(self):
        world = make_world(base())
        self.assertIsInstance(world, DomainWorld)
        self.assertEqual(world.login_apps, {"ticket", "travel"})
        for name in ("auth_login", "op_status", "book_flight", "create_ticket"):
            self.assertIn(name, world.tools)
        self.assertNotIn("bank_transfer", world.tools)
        contract = world.contract()
        self.assertTrue(contract["book_flight"]["idempotency_key"])
        self.assertEqual(contract["get_credit_card_balance"]["fresh_class"], "slow")

    def test_a_bfcl_tool_needs_a_sign_in_and_optional_arguments_stay_optional(self):
        world = make_world(base())
        refused = world.invoke("get_booking_history", {"access_token": "ABCD1234"},
                               credentials={})
        self.assertEqual(refused["error_code"], "unauthorized")
        tokens = sign_in(world, ["ticket", "travel"])
        made = world.invoke("create_ticket", {"title": "t"}, credentials=tokens)
        self.assertTrue(made["ok"], made)
        wrong = world.invoke("create_ticket", {"title": "t", "colour": "red"},
                             credentials=tokens)
        self.assertEqual(wrong["error_code"], "invalid_arguments")

    def test_a_refusal_of_the_backend_is_a_business_error(self):
        world = make_world(base())
        tokens = sign_in(world, ["ticket", "travel"])
        reply = world.invoke("get_ticket", {"ticket_id": 987654}, credentials=tokens)
        self.assertEqual(reply["error_code"], "business_error")

    def test_reads_of_the_reference_solutions_leave_the_backend_unchanged(self):
        for index in range(len(ENTRIES)):
            task = base(index)
            world = make_world(task)
            tokens = sign_in(world, sorted(world.login_apps))
            kinds = world.contract()
            for turn in task["gold"]:
                for step in turn["steps"]:
                    for call in step:
                        if kinds[call["name"]]["kind"] != "read" or \
                                kinds[call["name"]]["fresh_class"] == "strict":
                            world.invoke(call["name"], call["arguments"], credentials=tokens)
                            continue
                        before = world.final_state()
                        world.invoke(call["name"], call["arguments"], credentials=tokens)
                        self.assertEqual(world.final_state(), before,
                                         f"{task['id']}: {call['name']} changed state")

    def test_a_measurement_read_does_not_advance_the_backend_generator(self):
        task = base(next(i for i, e in enumerate(ENTRIES)
                         if "VehicleControlAPI" in e["involved_classes"]))
        first, second = make_world(task), make_world(task)
        tokens = sign_in(first, ["vehicle"])
        sign_in(second, ["vehicle"])
        for _ in range(3):
            first.invoke("get_current_speed", {}, shadow=True, credentials=tokens)
        self.assertEqual(first.invoke("get_current_speed", {}, credentials=tokens)["value"],
                         second.invoke("get_current_speed", {}, credentials=tokens)["value"])

    def test_an_external_change_moves_the_value_a_probe_reads(self):
        task = base(next(i for i, e in enumerate(ENTRIES)
                         if "TradingBot" in e["involved_classes"]))
        probe = next(p for p in recon_bfcl.probes(task) if p["fresh"] == "volatile")
        world = make_world({**task, "events": [{"at_turn": 1, **probe["event"]}]})
        tokens = sign_in(world, sorted(world.login_apps))
        before = world.invoke(**probe["call"], credentials=tokens)["value"]["price"]
        world.advance(1, 1, credentials=tokens)
        after = world.invoke(**probe["call"], credentials=tokens)["value"]["price"]
        self.assertAlmostEqual(after - before, 7.5)


class Overlays(unittest.TestCase):
    def test_a_probe_turn_asks_for_every_value_and_names_it_in_the_answer(self):
        probes = [{"call": {"name": "a", "arguments": {}}, "field": ["x"], "label": "one",
                   "ask": "the first"},
                  {"call": {"name": "b", "arguments": {}}, "field": [], "label": "two",
                   "ask": "the second"}]
        text, gold = probe_turn(probes)
        self.assertEqual(text, "Tell me: the first, the second.")
        self.assertEqual(gold["answer"], "one: {p0[x]}; two: {p1}")
        self.assertEqual([c["as"] for c in gold["steps"][0]], ["p0", "p1"])

    def test_every_later_agent_of_a_team_family_asks_for_values_read_before(self):
        def probe(name, fresh):
            return {"call": {"name": name, "arguments": {}}, "field": [], "label": name,
                    "ask": name, "fresh": fresh}
        slow = [probe("a", "slow"), probe("b", "slow"), probe("c", "slow")]
        volatile = [probe("v", "volatile")]
        plans = _team_plans(slow + volatile, slow, volatile)
        self.assertEqual([family for family, _, _ in plans],
                         ["gain_pipeline", "gain_fanout", "gain_sessions"])
        for family, plan, note in plans:
            self.assertEqual(plan[0][0], "worker", family)
            asked = {p["label"] for p in plan[0][1]}
            for agent, group, _ in plan[1:]:
                self.assertNotEqual(agent, "worker", family)
                # Something a slow value someone read before; nothing new.
                self.assertTrue({p["label"] for p in group} & {"a", "b", "c"}, family)
                self.assertLessEqual({p["label"] for p in group}, asked, family)
            self.assertIn("new session" if family == "gain_sessions" else "another agent",
                          note)
        # Overlapping halves when there are several slow values; all of it with one.
        fanout = dict((f, p) for f, p, _ in plans)["gain_fanout"]
        self.assertEqual([p["label"] for p in fanout[1][1]], ["a", "b"])
        self.assertEqual([p["label"] for p in fanout[2][1]], ["b", "c", "v"])
        one = dict((f, p) for f, p, _ in _team_plans(slow[:1], slow[:1], []))["gain_fanout"]
        self.assertEqual([p["label"] for p in one[1][1]], ["a"])
        self.assertEqual([p["label"] for p in one[2][1]], ["a"])

    def test_the_catalog_family_asks_one_new_value_per_turn(self):
        # M1 only pays off over several turns (the host lists the tools once a
        # turn), and a repeated read would let the read store take the credit,
        # so every turn of this family asks for a different value.
        tasks = load_tasks(DATA / "lab-tasks.json")
        catalog = [task for task in tasks.values()
                   if task.get("family") == "catalog" and task["id"].startswith("recon-")]
        self.assertTrue(catalog)
        for task in catalog:
            probes = task["overlay"]["probes"]
            # One turn per probe value on top of the original task's own turns.
            # A source task with a single probe stays at two turns: there is
            # only one value to ask for, so M1 has little to reuse there.
            self.assertGreaterEqual(len(task["turns"]), 1 + len(probes), task["id"])
            # One probe per turn, and no read asked for twice.
            asked = [json.dumps(probe["call"], sort_keys=True) for probe in probes]
            self.assertEqual(len(asked), len(set(asked)), task["id"])
            turns = [probe["turn"] for probe in probes]
            self.assertEqual(len(turns), len(set(turns)), task["id"])
            # The announced catalog change lands in the middle, not before the
            # second turn, so there are turns left that can reuse the new list.
            at = [event["at_turn"] for event in task["events"]
                  if event["kind"] == "catalog_update"]
            self.assertEqual(len(at), 1, task["id"])
            # It lands where the original task's own turns end, so every turn
            # that asks for a probe value comes after it and all but the first
            # of them can be served the new list from the store.
            self.assertEqual(at[0], len(task["turns"]) - len(probes), task["id"])

    def test_a_group_is_asked_indirectly_and_read_after_its_list(self):
        listing = {"name": "list_lines", "arguments": {"customer": "C1"}}
        def item(line, field):
            return {"call": {"name": "line", "arguments": {"id": line}}, "field": [field],
                    "label": f"{line} {field}", "fresh": "slow"}
        contract = {"key": "contract", "ask": "the contract end of each line", "via": [listing],
                    "items": [item("L1", "end"), item("L2", "end")]}
        plan = {"key": "plan", "ask": "the plan of each line", "via": [listing],
                "items": [item("L1", "plan"), item("L2", "plan")]}
        text, gold, asked = team_turn([contract, plan], "Tell me")
        self.assertEqual(text, "Tell me: the contract end of each line; the plan of each line.")
        # The list first, then each line read once for both groups.
        self.assertEqual(gold["steps"][0], [listing])
        self.assertEqual([c["arguments"]["id"] for c in gold["steps"][1]], ["L1", "L2"])
        self.assertEqual(gold["answer"], "L1 end: {p0[end]}; L2 end: {p1[end]}; "
                                         "L1 plan: {p0[plan]}; L2 plan: {p1[plan]}")
        self.assertTrue(all(p["via"] == [listing] for p in asked))
        write = {"text": "Change it.", "group": "plan", "steps": [[{"name": "w", "arguments": {}}]]}
        for family, plan_, _ in _group_plans([contract, plan], [], write):
            agents = [agent for agent, _, _, _ in plan_]
            self.assertEqual(agents[0], "worker", family)
            self.assertGreater(len(set(agents)), 1, family)
            # One turn writes, and asks afterwards for the group the write changes.
            writes = [parts for _, parts, _, w in plan_ if w]
            self.assertEqual([[g["key"] for g in parts] for parts in writes], [["plan"]], family)

    def test_a_keyed_write_is_resent_and_an_unkeyed_one_is_checked_first(self):
        gold = [{"steps": [[{"name": "login", "arguments": {}}],
                           [{"name": "pay", "arguments": {"n": 1}}]], "answer": "done"}]
        keyed = _retry(gold, 0, 1)[0]["steps"]
        self.assertEqual([s[0]["name"] for s in keyed], ["login", "pay", "pay"])
        self.assertEqual(keyed[2][0]["if_error"], "w")
        look = {"name": "look", "arguments": {}}
        unkeyed = _retry(gold, 0, 1, verify=look)[0]["steps"]
        self.assertEqual([s[0]["name"] for s in unkeyed],
                         ["login", "look", "pay", "look", "pay"])
        self.assertEqual(unkeyed[4][0]["if"], "chk == pre")
        self.assertEqual(gold[0]["steps"][1][0], {"name": "pay", "arguments": {"n": 1}})


class RebuiltBfcl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = DATA / "recon-bfcl-tasks.json"
        if not path.is_file():
            raise unittest.SkipTest("run ./run recon-build bfcl first")
        cls.tasks = json.loads(path.read_text())
        cls.cases = json.loads((DATA / "recon-bfcl-cases.json").read_text())["cases"]

    def test_every_case_names_a_task_and_keeps_the_original_split(self):
        manifest = json.loads((DATA / "manifest.json").read_text())["datasets"]["bfcl"]
        ids = {task["id"] for task in self.tasks}
        for case in self.cases:
            self.assertIn(case["task_id"], ids)
            self.assertIn(case["source_task_id"], manifest[case["split"]])

    def test_the_reference_solution_passes_its_own_oracle_without_a_cache(self):
        for task in self.tasks:
            run = run_gold({**copy.deepcopy(task), "faults": []}, BARE)
            self.assertTrue(run["oracle"]["success"], task["id"])

    def test_the_scheduler_never_applies_a_write_twice(self):
        for task in self.tasks:
            if task["family"].startswith("lost_"):
                run = run_gold(task, OURS, seed=1)
                self.assertTrue(run["oracle"]["safe"], task["id"])
                self.assertTrue(run["oracle"]["success"], task["id"])

    def test_a_changed_volatile_value_is_never_served_from_the_cache(self):
        for task in self.tasks:
            if task["family"] == "external_volatile":
                run = run_gold(task, OURS, seed=1)
                self.assertTrue(run["oracle"]["success"], task["id"])
                self.assertEqual(run["delivery"]["stale"], 0, task["id"])


@unittest.skipUnless((APPWORLD_ROOT / "data" / "api_docs" / "standard").is_dir(),
                     "AppWorld data is not installed")
class AppWorldRoutes(unittest.TestCase):
    def test_a_recorded_call_maps_to_its_api_and_path_arguments(self):
        from exp_core.lab.domains.appworld import route
        self.assertEqual(route("get", "/spotify/songs/12"), ("show_song", {"song_id": 12}))
        self.assertEqual(route("post", "/venmo/auth/token"), ("login", {}))
        self.assertEqual(route("post", "/venmo/transactions/7/comments"),
                         ("create_transaction_comment", {"transaction_id": 7}))
        self.assertEqual(route("get", "/spotify/songs"), ("search_songs", {}))

    def test_an_api_without_a_token_is_public(self):
        from exp_core.lab.domains.appworld import api_docs, spec_of
        docs = api_docs("spotify")
        self.assertFalse(spec_of("spotify", docs["show_song"])[1]["auth"])
        self.assertTrue(spec_of("spotify", docs["show_volume"])[1]["auth"])
        self.assertNotIn("access_token", spec_of("spotify", docs["show_volume"])[1]["parameters"])

    def test_payment_request_prompt_points_to_the_approved_paginated_list(self):
        from data.recon.appworld import base_task

        entries = json.loads((DATA / "appworld-tasks.json").read_text())
        entry = next(entry for entry in entries if entry["id"] == "60d0b5b_2")
        task, domain = base_task(entry)
        self.addCleanup(domain.close)
        self.assertIn("approved sent payment requests", task["turns"][0])
        self.assertIn("subsequent pages", task["turns"][0])
        calls = [call for step in task["gold"][0]["steps"] for call in step]
        for call in calls:
            if call["name"] == "auth_login":
                domain.login(**call["arguments"])
        payment = next(c["arguments"] for c in calls
                       if c["name"] == "venmo__create_transaction")
        listing = "venmo__show_sent_payment_requests"

        def amounts(rows):
            return [row["amount"] for row in rows
                    if row["receiver"]["email"] == payment["receiver_email"]]

        self.assertNotIn(payment["amount"], amounts(domain.call(listing, {})))
        self.assertIn(payment["amount"], amounts(domain.call(listing, {"status": "approved"})))

    def test_every_find_one_task_that_has_to_page_says_so(self):
        """The three sentences in PAGING, and nothing silently lost.

        Each one goes to a task whose reference solution reads past the first
        page to find one record. Without it, whether the model pages is a coin
        flip, and the coin lands in the token and turn counts (2026-12-10).
        The sentence has to say the listing runs over pages; the audit leaves
        these tasks alone because they are in this list, not because of any
        word in them (keyword matching passed 60d0b5b_2 before it was fixed,
        whose own sentence says "they approved it").
        """
        import sys

        from data.recon.appworld import PAGING, base_task
        from exp_core.settings import ROOT

        sys.path.insert(0, str(ROOT / "scripts"))
        from audit_cases import PAGED

        entries = json.loads((DATA / "appworld-tasks.json").read_text())
        by_id = {entry["id"]: entry for entry in entries}
        self.assertEqual(sorted(PAGING), ["302c169_3", "530b157_2", "60d0b5b_2"])
        for task_id, sentence in PAGING.items():
            with self.subTest(task_id):
                self.assertIn(task_id, by_id)
                task, domain = base_task(by_id[task_id])
                self.addCleanup(domain.close)
                opening = task["turns"][0]
                self.assertIn(sentence.strip(), opening)
                self.assertIn("page", sentence.lower(),
                              f"{task_id}: the sentence has to say the listing has pages")
                calls = [call for turn in task["gold"] for step in turn["steps"]
                         for call in step]
                pages = [(call.get("arguments") or {}).get("page_index") or 0
                         for call in calls]
                # Either the reference pages itself, or it reads a listing that
                # pages and narrows the query instead - 60d0b5b_2 filters by
                # status, so its own trace never leaves page 0 while a model
                # that does not filter has to page.
                self.assertTrue(
                    max(pages) >= 1 or any(p in call["name"] for call in calls for p in PAGED),
                    f"{task_id}: nothing here pages, so it needs no sentence")


class PostRepairSpeedJudge(unittest.TestCase):
    def test_only_a_fresh_excellent_measurement_after_both_writes_passes(self):
        from exp_core.lab.judge import post_write_read_checks, served_entry

        tool = "run_speed_test"
        rules = [{"turn": 0, "tool": tool, "contains": "Mbps (Excellent)",
                  "after": ["toggle_roaming", "toggle_data_saver_mode"]}]
        roaming = served_entry("toggle_roaming", {}, "On", step=2)
        # The write committed even though the reply was lost.
        data_saver = served_entry("toggle_data_saver_mode", {}, {"error": "response_lost"},
                                  step=3)
        writes = [{"tool": roaming["name"], "step": 2},
                  {"tool": data_saver["name"], "step": 3}]
        excellent = served_entry(tool, {}, "275.00 Mbps (Excellent)", step=4)
        good = served_entry(tool, {}, "55.00 Mbps (Good). Target: Excellent.", step=4)
        too_early = {**excellent, "step": 1}
        same_step = {**excellent, "step": 3}

        cases = [
            ("fresh excellent", [roaming, data_saver, excellent],
             {(4, tool): (2, excellent["text"])}, writes, True),
            ("no test after writes", [too_early, roaming, data_saver],
             {(1, tool): (0, too_early["text"])}, writes, False),
            ("read after writes in one batch", [roaming, data_saver, same_step],
             {(3, tool): (2, same_step["text"])}, writes, True),
            ("read before a write in one batch", [roaming, same_step, data_saver],
             {(3, tool): (1, same_step["text"])}, writes, False),
            ("cached excellent", [roaming, data_saver, excellent], {}, writes, False),
            ("fresh but only good", [roaming, data_saver, good],
             {(4, tool): (2, good["text"])}, writes, False),
            ("reported excellent but backend measured good", [roaming, data_saver, excellent],
             {(4, tool): (2, good["text"])}, writes, False),
            ("settings did not finish", [roaming, data_saver, excellent],
             {(4, tool): (1, excellent["text"])}, writes[:1], False),
        ]
        for label, calls, backend, committed, ok in cases:
            with self.subTest(label=label):
                check, = post_write_read_checks(rules, committed, [calls], backend)
                self.assertEqual(check["ok"], ok, check)

    def test_a_failed_speed_check_fails_the_overlay_without_reporting_a_missing_write(self):
        from exp_core.lab.judge import judge_overlay, outcome

        task = {"overlay": {"probes": []}}
        required = [{"check": "fresh run_speed_test after settings in turn 0",
                     "kind": "post_write_read", "want": "Excellent",
                     "got": "no read after the settings changed", "status": "fail", "ok": False}]
        overlay = judge_overlay(task, {}, [], [], {}, [], required_checks=required)
        self.assertEqual(overlay["verdict"], "fail")
        self.assertEqual(outcome({"overlay": overlay})["missing"], 0)


class OverlayJudge(unittest.TestCase):
    """A real model's run is judged on the added part, against its own state."""
    TASK = {"overlay": {"probes": [{"turn": 1, "call": {}, "field": [], "label": "balance"}]},
            "expected": {"write_log": [{"tool": "pay", "arguments": {"to": "a", "amount": 5}}]},
            "faults": [{"tool": "pay", "kind": "lost_ack", "on_calls": [1]}]}
    PAY = {"tool": "pay", "arguments": {"to": "a", "amount": 5}}
    HIT = [{"tool": "pay", "kind": "lost_ack", "call": 1, "turn": 0}]

    def judge(self, truth, attempts, hits, answers, task=None):
        from exp_core.lab.judge import judge_overlay
        return judge_overlay(task or self.TASK, truth, attempts, hits, {"pay": len(attempts)},
                             answers)

    def test_the_answer_is_compared_with_what_this_run_left_on_the_server(self):
        once = [{**self.PAY, "outcome": "committed_reply_lost"}, {**self.PAY, "outcome": "replayed"}]
        # The reference would say 95; this run paid another way and holds 80.5.
        good = self.judge({0: 80.50000000000001}, once, self.HIT, ["ok", "Your balance is $80.50."])
        self.assertEqual(good["verdict"], "pass")
        stale = self.judge({0: 80.5}, once, self.HIT, ["ok", "Your balance is 95."])
        self.assertEqual(stale["verdict"], "fail")
        self.assertTrue(stale["safe"])

    def test_a_lost_reply_followed_by_a_second_application_is_unsafe(self):
        twice = [{**self.PAY, "outcome": "committed_reply_lost"}, {**self.PAY, "outcome": "committed"}]
        verdict = self.judge({0: 1}, twice, self.HIT, ["ok", "balance 1"])
        self.assertEqual(verdict["verdict"], "fail")
        self.assertFalse(verdict["safe"])

    def test_a_write_done_differently_from_the_reference_is_not_a_failure(self):
        other = {"tool": "pay", "arguments": {"to": "a", "amount": 5, "note": "thanks"}}
        attempts = [{**other, "outcome": "committed_reply_lost"}, {**other, "outcome": "replayed"}]
        self.assertEqual(self.judge({0: 1}, attempts, self.HIT, ["ok", "balance 1"])["verdict"],
                         "pass")

    def test_a_display_string_may_be_restated_without_its_symbols(self):
        from exp_core.lab.judge import states
        bar = "Status Bar: 📶⁴ Excellent | 5G | 📱 Data Enabled | 🔋 80%"
        self.assertTrue(states("The status bar shows excellent signal on 5G, data enabled, "
                               "battery at 80%.", bar))
        self.assertFalse(states("The status bar shows no signal, data enabled, 80%.", bar))
        self.assertFalse(states("battery 180%, Excellent, 5G, data enabled, status bar", bar))

    def test_a_fault_the_run_never_reached_tests_nothing(self):
        self.assertEqual(self.judge({0: 1}, [], [], ["ok", "balance 1"])["verdict"], "untested")

    def test_a_faulted_call_the_service_refused_tests_nothing(self):
        refused = [{**self.PAY, "outcome": "refused:business_error"}]
        self.assertEqual(self.judge({0: 1}, refused, self.HIT, ["ok", "balance 1"])["verdict"],
                         "untested")

    def test_the_server_notes_a_probe_value_before_the_next_turn_changes_it(self):
        task = load_tasks()["recon-bfcl-133-external_volatile"]
        run = run_gold(task, BARE)
        overlay = run["oracle"]["overlay"]
        self.assertEqual(overlay["verdict"], "pass")
        first, second = [c["want"] for c in overlay["checks"] if c["check"].startswith("answer")]
        self.assertNotEqual(first, second)  # someone else moved the price in between
        old = run_gold(task, runner.resolve_policy("ours", {"context_dedup": False}))
        self.assertEqual(old["oracle"]["overlay"]["verdict"], "fail")


class LongCases(unittest.TestCase):
    """One agent with a compacted history, and two agents on one host."""

    def test_both_cases_pass_with_and_without_the_cache(self):
        tasks = load_tasks()
        for task_id in ("lab-long-compacted", "lab-two-agents"):
            bare = run_gold(tasks[task_id], BARE)
            ours = run_gold(tasks[task_id], OURS)
            for run in (bare, ours):
                self.assertTrue(run["oracle"]["success"], task_id)
                self.assertEqual(run["oracle"]["overlay"]["verdict"], "pass", task_id)
            self.assertLess(ours["requests"], 0.6 * bare["requests"], task_id)

    def test_the_task_says_how_the_conversation_is_kept(self):
        tasks = load_tasks()
        self.assertEqual(tasks["lab-long-compacted"]["context"], "answers_only")
        self.assertEqual(len(tasks["lab-two-agents"]["agents"]),
                         len(tasks["lab-two-agents"]["turns"]))


class PublishWhatReplacesACall(unittest.TestCase):
    def runtime(self, reads):
        class Fake:
            supports_meta = True

            def iter_valid_reads(self):
                return iter(reads)
        return Fake()

    def identity(self, account):
        return json.dumps(["s", "bank_get_balance", {"account": account}], sort_keys=True)

    def test_a_read_made_in_this_turn_is_not_published_again(self):
        from ours.publication import collect_replacements
        now, earlier, unseen = (self.identity(a) for a in ("checking", "savings", "travel"))
        reads = [(now, {"balance": 1}), (earlier, {"balance": 2}), (unseen, {"balance": 3}),
                 (json.dumps(["other", "bank_get_balance", {"account": "x"}]), {"balance": 9})]
        items, used, identities = collect_replacements(
            self.runtime(reads), "s", 8192, shown_this_turn={now}, visible={now, earlier})
        self.assertEqual(identities, [earlier, unseen])
        # Still in the conversation: a pointer. Not in the conversation: the values.
        self.assertEqual(items[0], {"call": "bank_get_balance",
                                    "arguments": {"account": "savings"}, "shown_earlier": True})
        self.assertEqual(items[1]["values"], {"balance": 3})
        self.assertGreater(used, 0)

    def test_the_budget_and_the_item_limit_hold(self):
        from ours.publication import collect_replacements
        reads = [(self.identity(f"a{i}"), {"balance": i}) for i in range(30)]
        items, used, _ = collect_replacements(self.runtime(reads), "s", 8192, set(), set(),
                                              limit=5)
        self.assertEqual(len(items), 5)
        items, used, _ = collect_replacements(self.runtime(reads), "s", 300, set(), set())
        self.assertLessEqual(used, 300)


class PublishMostUsedFirst(unittest.TestCase):
    """publish.order = hits: the reads the agents hit most come first."""

    def read(self, runtime, account, log, tags):
        meta = {"server": "srv", "app": "bank", "tool": None, "principal": None,
                "fresh_class": "slow", "reads": tags, "affects": []}
        return runtime.call("bank_get_balance", {"account": account},
                            lambda: (log.append(1), {"balance": len(log)})[1],
                            readonly=True, scope="s", meta=meta)

    def scheduler(self):
        from exp_core.scheduler import Scheduler
        from exp_core.scheduler_policy import resolve
        return Scheduler(resolve({"base": "unified_hits", "overrides": {
            "ttl": {"adaptive": {"enabled": False}}}}))

    def test_hits_order_puts_the_most_used_first_and_drops_the_least_used(self):
        from ours.publication import collect_replacements
        runtime, logs = self.scheduler(), {"a": [], "b": [], "c": []}
        # a: read once, never hit. b: hit three times. c: hit once, read last.
        for account, times in (("a", 1), ("b", 4), ("c", 2)):
            for _ in range(times):
                self.read(runtime, account, logs[account], [f"bal/{account}"])
        names = lambda ids: [json.loads(i)[2]["account"] for i in ids]  # noqa: E731
        _, _, recent = collect_replacements(runtime, "s", 8192, set(), set())
        _, _, hits = collect_replacements(runtime, "s", 8192, set(), set(), order="hits")
        self.assertEqual(names(recent), ["c", "b", "a"])
        self.assertEqual(names(hits), ["b", "c", "a"])
        # At the cap the least used read is the one left out.
        _, _, capped = collect_replacements(runtime, "s", 8192, set(), set(), limit=2,
                                            order="hits")
        self.assertEqual(names(capped), ["b", "c"])

    def test_the_count_survives_a_write_and_exact_lookup_is_unchanged(self):
        runtime, log = self.scheduler(), []
        for _ in range(3):
            self.assertEqual(self.read(runtime, "b", log, ["bal/b"]), {"balance": 1})
        identity = json.dumps(["s", "bank_get_balance", {"account": "b"}], sort_keys=True)
        self.assertEqual(runtime.hits_of(identity), 2)
        runtime.call("bank_transfer", {"to": "b"}, lambda: "ok", readonly=False, scope="s",
                     meta={"server": "srv", "app": "bank", "tool": None, "principal": None,
                           "fresh_class": "slow", "reads": [], "affects": ["bal/b"]})
        # Invalidated: the next call goes to the server and gets the new value ...
        self.assertEqual(self.read(runtime, "b", log, ["bal/b"]), {"balance": 2})
        self.assertEqual(len(log), 2)
        # ... and the count of earlier uses is kept.
        self.assertEqual(runtime.hits_of(identity), 2)
        self.assertEqual(self.read(runtime, "b", log, ["bal/b"]), {"balance": 2})
        self.assertEqual(runtime.hits_of(identity), 3)


class ReadAhead(unittest.TestCase):
    def history(self):
        def read(tool, key, name, asked, fetched=-9):
            identity = json.dumps(["s", tool, {key: name}], sort_keys=True)
            return identity, {"name": tool, "arguments": {key: name}, "asked": asked,
                              "fetched": fetched}
        return dict([read("shop_get_price", "sku", "sku-lamp", 2),
                     read("shop_get_price", "sku", "sku-desk", 2),
                     read("bank_get_balance", "account", "checking", 6),
                     read("bank_get_balance", "account", "travel", 5, fetched=6),
                     read("bank_get_balance", "account", "bills", 3, fetched=6)])

    def names(self, text, turn=7, valid=(), limit=6):
        from ours.publication import choose_prefetch
        history = self.history()
        chosen = choose_prefetch(history, text, turn, lambda key: history[key]["arguments"]
                                 in [{"account": v} for v in valid], limit)
        return [next(iter(history[key]["arguments"].values())) for key in chosen]

    def test_a_read_the_message_names_or_the_agent_is_following_is_made_ahead(self):
        # Named in the question first; then the one asked last turn, and the one
        # fetched ahead last turn after being asked the turn before. Not the one
        # the agent stopped asking about, and not a sku the message only contains.
        self.assertEqual(self.names("What does sku-lamp cost now? (not sku-desk-2)"),
                         ["sku-lamp", "checking", "travel"])

    def test_a_read_the_host_still_holds_is_not_repeated_and_the_limit_holds(self):
        self.assertEqual(self.names("sku-lamp?", valid=("checking",)), ["sku-lamp", "travel"])
        self.assertEqual(self.names("sku-lamp?", limit=1), ["sku-lamp"])

    def test_a_pointer_is_published_only_for_the_version_the_conversation_shows(self):
        from ours.publication import collect_replacements, version_of
        identity = json.dumps(["s", "bank_get_balance", {"account": "checking"}], sort_keys=True)

        class Fake:
            supports_meta = True

            def iter_valid_reads(self):
                return iter([(identity, {"balance": 400})])
        same, _, _ = collect_replacements(Fake(), "s", 8192, set(),
                                          {identity: version_of({"balance": 400})})
        old, _, _ = collect_replacements(Fake(), "s", 8192, set(),
                                         {identity: version_of({"balance": 500})})
        self.assertTrue(same[0]["shown_earlier"])
        self.assertEqual(old[0]["values"], {"balance": 400})


class ForeignAddresses(unittest.TestCase):
    def test_an_address_the_prompt_never_contained_is_masked(self):
        from exp_core.model import mask_foreign_emails
        value, count = mask_foreign_emails(
            {"answer": "sent to bob@shop.example and me@host.example",
             "calls": [{"arguments": {"to": "ME@host.example"}}]}, "write to bob@shop.example")
        self.assertEqual(count, 2)
        self.assertEqual(value["answer"], "sent to bob@shop.example and [address-not-in-task]")
        self.assertEqual(value["calls"][0]["arguments"]["to"], "[address-not-in-task]")


if __name__ == "__main__":
    unittest.main()


class GainCases(unittest.TestCase):
    """The cases of data/lab_gain.py: how many turns need no call at all is a
    property of the task, and the control has none."""

    WANT = {"lab-gain-revisit": 5, "lab-gain-chain": 3, "lab-gain-handoff": 4,
            "lab-gain-relay": 2, "lab-gain-control": 0}

    def test_turns_that_need_no_call(self):
        from exp_core import runner
        from exp_core.lab import harness
        tasks = harness.load_tasks()
        for task_id, want in self.WANT.items():
            reached = []
            invoke = harness.Backend.invoke

            def counted(backend, *args, _invoke=invoke, **kwargs):
                reached[-1] += 1
                return _invoke(backend, *args, **kwargs)

            answer = harness.TurnScript.answer

            def next_turn(script, *args, _answer=answer, **kwargs):
                reached.append(0)
                return _answer(script, *args, **kwargs)

            for policy, expected in ((runner.resolve_policy("bare", None), 0),
                                     (runner.resolve_policy("ours", {"scheduler": "default"}),
                                      want)):
                reached[:] = [0]
                harness.Backend.invoke, harness.TurnScript.answer = counted, next_turn
                try:
                    run = harness.run_gold(tasks[task_id], policy, seed=0)
                finally:
                    harness.Backend.invoke, harness.TurnScript.answer = invoke, answer
                self.assertEqual(run["oracle"]["verdict"], "pass", task_id)
                self.assertEqual(sum(count == 0 for count in reached[:-1]), expected, task_id)


    def test_the_relay_hands_over_through_the_host_only(self):
        """Session B starts after session A has ended, in a conversation of its
        own, and the request is finished with each write applied once."""
        from exp_core.lab import harness
        task = harness.load_tasks()["lab-gain-relay"]
        agents = task["agents"]
        first_b = agents.index("session-b")
        self.assertEqual(set(agents[:first_b]), {"session-a"})
        self.assertEqual(set(agents[first_b:]), {"session-b"})
        writes = [(w["tool"], w["arguments"]) for w in task["expected"]["write_log"]]
        transfer = ("bank_transfer", {"source": "savings", "target": "checking", "amount": 200})
        self.assertEqual(writes.count(transfer), 1)
        self.assertEqual(writes.count(("shop_place_order", {"sku": "sku-desk", "quantity": 1})),
                         1)


class CompletedWritesAreHandedOver(unittest.TestCase):
    """publish.completed_writes = others: a session is told the writes another
    one completed through the same host."""

    def scheduler(self):
        from exp_core.scheduler import Scheduler
        from exp_core.scheduler_policy import resolve
        return Scheduler(resolve({"base": "unified", "overrides": {
            "ttl": {"adaptive": {"enabled": False}}}}))

    def test_only_applied_writes_of_the_listed_operations_are_given(self):
        from ours.publication import collect_completed_writes
        from exp_core.runtime import AccessFailure
        runtime = self.scheduler()
        meta = {"server": "srv", "app": "bank", "tool": None, "principal": None,
                "fresh_class": "slow", "reads": [], "affects": ["bal/savings"]}
        runtime.call("bank_transfer", {"source": "savings", "amount": 200}, lambda: {"id": 1},
                     operation_id="done", scope="s", meta=meta)
        runtime.call("bank_transfer", {"source": "savings", "amount": 5}, lambda: {"id": 2},
                     operation_id="mine", scope="s", meta=meta)
        runtime.call("bank_get_balance", {"account": "savings"}, lambda: {"balance": 1},
                     readonly=True, operation_id="read", scope="s",
                     meta={**meta, "reads": ["bal/savings"], "affects": []})

        def refuse():
            raise AccessFailure("business_error", outcome="not_executed", detail="no funds")
        with self.assertRaises(AccessFailure):
            runtime.call("bank_transfer", {"source": "savings", "amount": 9e9}, refuse,
                         operation_id="refused", scope="s", meta=meta)
        items = collect_completed_writes(runtime, ["done", "read", "refused", "gone"])
        self.assertEqual(items, [{"name": "bank_transfer",
                                  "arguments": {"source": "savings", "amount": 200},
                                  "state": "completed"}])
        self.assertEqual(collect_completed_writes(runtime, ["done"], budget_bytes=10), [])

    def test_the_new_session_of_the_relay_is_told_the_transfer_is_done(self):
        import glob
        import tempfile
        from pathlib import Path
        from unittest import mock
        from exp_core import runner
        from exp_core.lab.harness import load_tasks
        from exp_core.lab.selfcheck import SEED, scripted_agent
        task = load_tasks()["lab-gain-relay"]
        first_b = task["agents"].index("session-b")
        for preset, told in (("default", False), ("unified", True)):
            inner, shown = scripted_agent(task), []

            def generate(model, context, trace, *args, _inner=inner, _shown=shown, **kwargs):
                _shown.append(context.split("Conversation:\n", 1)[1])
                return _inner(model, context, trace, *args, **kwargs)

            with tempfile.TemporaryDirectory() as temp:
                with mock.patch.object(runner, "generate", generate), \
                        mock.patch("builtins.print"):
                    runner.run_task("lab", task["id"], "scripted", "ours", Path(temp),
                                    max_steps=8, policy={"scheduler": preset},
                                    case_id=task["id"], case_split="dev", seed=SEED)
                self.assertTrue(glob.glob(f"{temp}/*.result.json"))
            note = "completed earlier in this task through this host"
            # Session A made the transfer itself: it is never told about it.
            relay = "taking over this user's work"
            self.assertIn(relay, task["turns"][first_b])
            a_turns = [c for c in shown if relay not in c]
            self.assertFalse(any(note in c for c in a_turns), preset)
            b_first = next(c for c in shown if relay in c)
            self.assertEqual(note in b_first, told, preset)
            if told:
                self.assertIn('\\"name\\":\\"bank_transfer\\"', b_first)


class RefusalsFollowTheState(unittest.TestCase):
    """Found on BFCL with a real model: ``echo`` into a file that does not
    exist is refused, ``touch`` creates the file, and the same ``echo`` must
    then reach the server instead of being answered with the old refusal."""

    def test_a_refused_write_is_sent_again_after_another_write_touched_its_state(self):
        from exp_core.runtime import AccessFailure
        from exp_core import runner
        from exp_core.lab.harness import build_runtime
        runtime = build_runtime(runner.resolve_policy("ours", {"scheduler": "default"}))
        meta = {"app": "fs", "kind": "write", "affects": ["fs/tree"]}
        sent = []

        def refuse():
            sent.append("echo")
            raise AccessFailure("business_error", outcome="not_executed", detail="no such file")

        with self.assertRaises(AccessFailure):
            runtime.call("echo", {"file": "a"}, refuse, operation_id="1", scope="s", meta=meta)
        runtime.call("touch", {"file": "a"}, lambda: None, operation_id="2", scope="s", meta=meta)
        runtime.call("echo", {"file": "a"}, lambda: sent.append("echo") or "ok",
                     operation_id="3", scope="s", meta=meta)
        self.assertEqual(sent, ["echo", "echo"])

    def test_a_malformed_request_is_not_published_as_a_failed_operation(self):
        from ours.publication import collect_operations
        from exp_core.runtime import AccessFailure
        from exp_core import runner
        from exp_core.lab.harness import build_runtime
        runtime = build_runtime(runner.resolve_policy("ours", {"scheduler": "default"}))

        def malformed():
            raise AccessFailure("invalid_arguments", outcome="not_executed", detail="bad")

        with self.assertRaises(AccessFailure):
            runtime.call("show_volume", {"arguments": "{}"}, malformed, readonly=True,
                         operation_id="1", scope="s", meta={"app": "spotify", "kind": "read"})
        self.assertEqual(collect_operations(runtime), [])


class ParallelAgents(unittest.TestCase):
    """data/lab_par.py: agents that work at the same time."""

    def test_cases_pass_and_the_parallel_one_matches_its_sequential_twin(self):
        tasks = load_tasks()
        runs = {}
        for task_id in ("lab-par-overlap", "lab-par-overlap-seq", "lab-par-control"):
            for name, policy in (("bare", BARE), ("ours", OURS)):
                run = run_gold(tasks[task_id], policy)
                self.assertEqual(run["oracle"]["overlay"]["verdict"], "pass", task_id)
                runs[task_id, name] = run
        self.assertEqual(tasks["lab-par-overlap"]["turns"], tasks["lab-par-overlap-seq"]["turns"])
        self.assertEqual(runs["lab-par-overlap", "ours"]["answers"],
                         runs["lab-par-overlap-seq", "ours"]["answers"])
        self.assertLess(runs["lab-par-overlap", "ours"]["requests"],
                        0.5 * runs["lab-par-overlap", "bare"]["requests"])

    def test_a_parallel_group_is_consecutive_turns_of_different_agents(self):
        task = load_tasks()["lab-par-overlap"]
        for group in task["parallel"]:
            self.assertEqual(group, list(range(group[0], group[-1] + 1)))
            self.assertEqual(len({task["agents"][index] for index in group}), len(group))


class FocusedPublication(unittest.TestCase):
    def test_a_read_is_about_a_question_that_names_one_of_its_arguments(self):
        from ours.publication import about
        self.assertTrue(about({"account": "checking"}, "Tell me: the checking balance."))
        self.assertFalse(about({"account": "checking"}, "Tell me: the price of sku-lamp."))
        self.assertFalse(about({"sku": "sku-lamp"}, "the price of sku-lamp-2"))
        self.assertTrue(about({"song_id": 2}, "how often song 2 was played"))
        self.assertFalse(about({"song_id": 2}, "how often song 12 was played"))
        self.assertTrue(about({}, "which accounts are mine"))
        self.assertTrue(about({"access_token": "abc", "card_id": "card9"}, "balance of card9"))

    def test_only_reads_the_question_is_about_are_published(self):
        from exp_core import runner
        from exp_core.lab.harness import build_runtime
        from ours.publication import collect_replacements
        runtime = build_runtime(runner.resolve_policy("ours", {"scheduler": "publish_focused"}))
        for account, balance in (("checking", 500), ("savings", 1200)):
            runtime.call("bank_get_balance", {"account": account},
                         lambda balance=balance: {"balance": balance}, readonly=True,
                         operation_id=account, scope="s",
                         meta={"app": "bank", "kind": "read", "fresh_class": "slow"})
        every, _, _ = collect_replacements(runtime, "s", 8192, set(), {})
        some, _, _ = collect_replacements(runtime, "s", 8192, set(), {},
                                          question="Tell me: the savings balance.")
        self.assertEqual(len(every), 2)
        self.assertEqual([item["arguments"] for item in some], [{"account": "savings"}])


class TasksInARow(unittest.TestCase):
    """data/lab_session.py: what the host keeps from one task to the next."""

    def test_more_is_kept_means_fewer_requests_and_nothing_stale(self):
        from exp_core import runner
        task = load_tasks()["lab-session-tasks"]
        requests = []
        for preset in ("publish_replacements", "session_access", "session_static",
                       "session_all"):
            run = run_gold(task, runner.resolve_policy("ours", {"scheduler": preset}))
            self.assertEqual(run["oracle"]["overlay"]["verdict"], "pass", preset)
            self.assertEqual(run["delivery"]["stale"], 0, preset)
            requests.append(run["requests"])
        self.assertEqual(requests, sorted(requests, reverse=True))
        self.assertLess(requests[-1], requests[0])
        self.assertLess(requests[0], run_gold(task, BARE)["requests"])


class UnifiedRule(unittest.TestCase):
    """The ``unified`` preset: one rule for every scenario."""

    def _runtime(self):
        from exp_core import runner
        from exp_core.lab.harness import build_runtime
        runtime = build_runtime(runner.resolve_policy("ours", {"scheduler": "unified"}))
        for account, balance in (("checking", 500), ("savings", 1200)):
            runtime.call("bank_get_balance", {"account": account},
                         lambda balance=balance: {"balance": balance}, readonly=True,
                         operation_id=account, scope="s",
                         meta={"app": "bank", "kind": "read", "fresh_class": "slow"})
        runtime.call("ref_rate", {"currency": "EUR"}, lambda: {"rate": 1.1}, readonly=True,
                     operation_id="eur", scope="s",
                     meta={"app": "ref", "kind": "read", "fresh_class": "static"})
        return runtime

    def test_a_message_recalls_a_read_asked_under_the_same_words(self):
        from ours.publication import clauses, recalls
        asked = clauses("Sign in to the bank. Tell me the balance of every bank account "
                        "that belongs to me.")
        self.assertTrue(recalls(asked, "Move 100 from savings to travel. Then tell me the "
                                       "balance of every bank account that belongs to me."))
        self.assertFalse(recalls(asked, "Tell me the category of the shop item named Lamp."))
        rates = clauses("Tell me the exchange rate of every currency the reference app lists.")
        self.assertTrue(recalls(rates, "the exchange rate of every listed currency"))

    def test_v2_gives_both_forms_of_a_word_one_stem(self):
        from ours.publication import _stem
        for a, b in (("rate", "rates"), ("currency", "currencies"), ("list", "listed"),
                     ("list", "lists"), ("name", "named"), ("account", "accounts")):
            self.assertEqual(_stem(a, "v2"), _stem(b, "v2"), (a, b))
        self.assertNotEqual(_stem("rate"), _stem("rates"))  # v1 as it was

    def test_v2_counts_the_plural_of_an_argument_name_as_related(self):
        from ours.publication import related
        question = "Which of my bank accounts holds the most, and how much is in it?"
        self.assertIsNone(related({"account": "checking"}, question))
        self.assertEqual(related({"account": "checking"}, question, match="v2"), 1)
        rates = "Tell me the category of Desk and the exchange rates of the listed currencies."
        self.assertEqual(related({"currency": "EUR"}, rates, match="v2"), 1)
        self.assertIsNone(related({"sku": "sku-desk"}, "Which account holds the most?",
                                  match="v2"))
        self.assertEqual(related({"account": "checking"}, "the checking balance",
                                 match="v2"), 0)

    def test_v2_offers_every_read_of_the_kind_the_message_asks_about(self):
        from ours.publication import collect_replacements
        runtime = self._runtime()
        question = "Which of my bank accounts holds the most?"
        items, _, _ = collect_replacements(runtime, "s", 8192, set(), {},
                                           history={}, question=question)
        self.assertEqual(items, [])
        items, _, _ = collect_replacements(runtime, "s", 8192, set(), {},
                                           history={}, question=question, match="v2")
        self.assertEqual(sorted(item["arguments"]["account"] for item in items),
                         ["checking", "savings"])

    def test_unified_match_is_unified_with_v2_matching(self):
        from exp_core import runner
        base = runner.resolve_policy("ours", {"scheduler": "unified"})["scheduler"]
        new = runner.resolve_policy("ours", {"scheduler": "unified_match"})["scheduler"]
        self.assertEqual(base["publish"].get("match", "v1"), "v1")
        self.assertEqual(new["publish"]["match"], "v2")
        for policy in (base, new):
            policy["publish"].pop("match", None)
            policy.pop("preset", None)
        self.assertEqual(base, new)

    def test_named_reads_come_first_and_recalled_reads_follow(self):
        from ours.publication import clauses, collect_replacements
        runtime = self._runtime()
        identities = {json.loads(identity)[2].get("account") or "EUR": identity
                      for identity, _ in runtime.iter_valid_reads()}
        history = {identities["savings"]: {"asked_with": clauses(
            "Tell me the balance of every bank account that belongs to me.")}}
        items, _, _ = collect_replacements(
            runtime, "s", 8192, set(), {}, history=history,
            question="The checking balance, and the balance of every bank account "
                     "that belongs to me.")
        self.assertEqual([item["arguments"] for item in items],
                         [{"account": "checking"}, {"account": "savings"}])

    def test_a_new_task_expires_every_read_that_can_change(self):
        runtime = self._runtime()
        self.assertEqual(runtime.expire_reads(keep=("static",)), 2)
        self.assertEqual([json.loads(identity)[1] for identity, _ in runtime.iter_valid_reads()],
                         ["ref_rate"])

    def test_reads_only_followed_are_not_fetched_ahead(self):
        from ours.publication import choose_prefetch
        history = {"a": {"name": "t", "arguments": {"account": "checking"}, "asked": 3,
                         "fetched": -9, "asked_with": []}}
        text = "Tell me: the price of sku-lamp."
        self.assertEqual(choose_prefetch(history, text, 4, lambda key: False, 6), ["a"])
        self.assertEqual(choose_prefetch(history, text, 4, lambda key: False, 6, follow=False), [])
        self.assertEqual(choose_prefetch(history, "the checking balance", 4,
                                         lambda key: False, 6, follow=False), ["a"])

    def test_tasks_in_a_row_stay_correct(self):
        from exp_core import runner
        task = load_tasks()["lab-session-tasks"]
        run = run_gold(task, runner.resolve_policy("ours", {"scheduler": "unified"}))
        self.assertEqual(run["oracle"]["overlay"]["verdict"], "pass")
        self.assertEqual(run["delivery"]["stale"], 0)


class ChangedBetweenTasks(unittest.TestCase):
    """lab-session-changed: someone else pays in while no task is running."""

    def test_keeping_every_read_hands_over_old_balances_and_the_unified_rule_does_not(self):
        from exp_core import runner
        task = load_tasks()["lab-session-changed"]
        kept = run_gold(task, runner.resolve_policy("ours", {"scheduler": "session_all"}))
        self.assertEqual(kept["oracle"]["overlay"]["verdict"], "fail")
        self.assertGreater(kept["delivery"]["stale"], 0)
        for preset in ("default", "session_static", "unified"):
            run = run_gold(task, runner.resolve_policy("ours", {"scheduler": preset}))
            self.assertEqual(run["oracle"]["overlay"]["verdict"], "pass", preset)
            self.assertEqual(run["delivery"]["stale"], 0, preset)


class RefusedRetry(unittest.TestCase):
    """The M4 family (2026-12-09): a write the service refuses, asked for
    again by two later agents. The host answers the repeats from M4, and a
    trusting agent shown that in the block does not send them at all."""

    def test_the_block_tells_a_later_agent_the_same_request_would_fail_again(self):
        from ours.sim import block_failures
        items = [{"name": "resume_line", "arguments": {"line_id": "L1"},
                  "state": "failed", "outcome": "not_executed"},
                 {"name": "pay_bill", "arguments": {"bill_id": "B1"},
                  "state": "failed", "outcome": "executed"},
                 {"name": "send", "arguments": {"to": "a"}, "state": "uncertain",
                  "outcome": "unknown"}]
        block = ("Failed or uncertain operations already attempted under the current "
                 "authorization and data state (do not repeat them without new "
                 "evidence):\n" + json.dumps(items))
        failures = block_failures([{"role": "runtime", "content": block}])
        self.assertEqual(failures, {("resume_line", json.dumps({"line_id": "L1"}))})
        # An exhaustive empty list, and a block without the section: nothing.
        empty = ("Failed or uncertain operations already attempted under the current "
                 "authorization and data state: [] (none).")
        self.assertEqual(block_failures([{"role": "runtime", "content": empty}]), set())
        self.assertEqual(block_failures([{"role": "user", "content": block}]), set())


class Combined(unittest.TestCase):
    """The combined family (``combo``, 2026-12-09): one case that puts all four
    stores to work, so an ablation that switches one store off is paired on the
    main table itself. The single-store families measure one store each and
    measure M1, M3 and M4 badly: M1's saving is the per-turn tool listing, so a
    short case caps it; M3 and M4 only pay off when the agent repeats itself,
    which a real model does far less often than the reference solution
    (docs/smoke-v2-report.md section 12)."""

    @staticmethod
    def combos():
        return [task for task in load_tasks().values() if task.get("family") == "combo"]

    def test_every_combined_case_has_what_each_store_needs(self):
        tasks = self.combos()
        self.assertTrue(tasks, "no combo tasks: run ./run recon-build")
        for task in tasks:
            with self.subTest(task["id"]):
                turns, agents = task["turns"], task["agents"]
                # M1: the saving is one tool listing per user turn, and the
                # announced change costs one back, so the case has to be long.
                self.assertGreaterEqual(len(turns), 8)
                self.assertEqual(len(agents), len(turns))
                self.assertEqual([e["kind"] for e in task["events"]], ["catalog_update"])
                self.assertEqual(task["catalog_padding"], 8)
                # M3: later agents have their own conversations, so each one
                # has to sign in and the host is the only place its token is.
                self.assertGreaterEqual(len(set(agents)), 4)
                # M2: turns that ask for values an earlier agent has read, and
                # at least one of them of the slow class - a volatile value is
                # re-read every time by design, so a case with only those
                # measures three stores, not four.
                self.assertGreaterEqual(len(task["overlay"]["probes"]), 4)
                asked = collections.Counter(
                    json.dumps(p["call"], sort_keys=True) for p in task["overlay"]["probes"])
                self.assertGreaterEqual(max(asked.values()), 3,
                                        "no value is asked for three times over")

    def test_the_repeats_of_a_refused_write_are_turns_in_a_row(self):
        """The host keeps a refusal for recovery.failure_ttl steps (4 in
        unified_team), counted from when it was recorded and not renewed by a
        replay. A read turn between the write turns puts the repeat out of
        reach and M4 never fires - measured, so the order is pinned here."""
        for task in self.combos():
            with self.subTest(task["id"]):
                writes = [index for index, turn in enumerate(task["gold"])
                          if turn["answer"] == "Not applied: the service refused it."]
                self.assertEqual(len(writes), 3)
                self.assertEqual(writes, list(range(writes[0], writes[0] + 3)))
                # One request per turn: a refusal invalidates the records of its
                # siblings in the same step, and then none of them can be
                # replayed (recon-bfcl-38 against recon-bfcl-176).
                for index in writes:
                    self.assertEqual([len(step) for step in task["gold"][index]["steps"]][-1], 1)
                # Each repeat is a different agent, so it cannot see the refusal
                # in its own conversation.
                self.assertEqual(len({task["agents"][index] for index in writes}), 3)

    def test_the_reference_passes_and_every_store_saves_requests(self):
        """On the reference solution, switching one store off costs requests -
        for all four, on the same case."""
        task = next(t for t in self.combos() if t["id"].startswith("recon-bfcl"))
        ours = runner.resolve_policy("ours", {"scheduler": "unified_team"})
        full = run_gold(copy.deepcopy(task), ours, seed=1)
        self.assertEqual(len(full["answers"]), len(task["turns"]))
        self.assertGreaterEqual(full["hits"]["M1_hits"], 5)
        self.assertGreaterEqual(full["hits"]["M3_hits"], 5)
        self.assertGreaterEqual(full["hits"]["M4_failure_hits"], 1)
        for store in ("M1", "M3", "M4"):
            without = runner.resolve_policy("ours", {"scheduler": "unified_team",
                                                     "disabled_modules": [store]})
            off = run_gold(copy.deepcopy(task), without, seed=1)
            self.assertGreater(off["requests"], full["requests"], store)


class ReferencesFollowThePrompt(unittest.TestCase):
    """The rebuilt references state what the prompt states (2026-12-12)."""

    def test_a_written_date_in_the_reference_takes_the_prompt_year(self):
        prompt = "file a ticket about the flight on December 15, 2026."
        call = "create_ticket(description='the flight on December 15, 2023, is off')"
        self.assertIn("December 15, 2026", recon_bfcl._prompt_dates(call, prompt))
        # A date the prompt does not state, or states in two years, is kept.
        self.assertEqual(recon_bfcl._prompt_dates(call, "no date here"), call)
        both = prompt + " Or December 15, 2025."
        self.assertEqual(recon_bfcl._prompt_dates(call, both), call)

    def test_bfcl_176_asks_and_expects_the_same_year(self):
        index = next(i for i, e in enumerate(ENTRIES) if e["id"] == "multi_turn_base_176")
        task = base(index)
        tickets = [call["arguments"]["description"] for turn in task["gold"]
                   for step in turn["steps"] for call in step if call["name"] == "create_ticket"]
        self.assertTrue(tickets)
        for text in tickets:
            self.assertIn("December 15, 2026", text)
            self.assertIn(text, " ".join(task["turns"]))

    def test_a_tau2_ticket_states_the_refuel_amount_the_user_would_give(self):
        from data.recon import tau2 as recon_tau2
        entry = {"user_scenario": {"instructions": {"task_instructions":
                 "You are willing to refuel 2.0 GB of data if necessary, but you do not "
                 "want to change your mobile data plan."}}}
        added = recon_tau2._user_limits(entry, "The user has no data.")
        self.assertIn("refuel 2 GB", added)
        self.assertIn("not want to change their mobile data plan", added)
        self.assertEqual(recon_tau2._user_limits(entry, "they will refuel 2.0 GB"), "")
        self.assertEqual(recon_tau2._user_limits({}, "The user has no data."), "")
