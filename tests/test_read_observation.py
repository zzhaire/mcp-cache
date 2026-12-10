import json
import unittest
from exp_core.read_observation import ReadObservation
from ours.publication import collect_replacements
from exp_core.scheduler_policy import resolve
from exp_core.runner import avoidable_repeat


class Observation(unittest.TestCase):
    def setUp(self):
        self.obs = ReadObservation()
        self.identity = json.dumps(['scope', 'balance', {}])

    def decision(self, **kw):
        params = dict(turn=0, step=0, speaker='a', task=0, compact=False,
                      recheck=False, published={}, cache_versions={})
        params.update(kw)
        return self.obs.decision(**params)

    def call(self, context, value=10, truth=None):
        event = self.obs.before(context, identity=self.identity, subject='user', name='balance',
                                arguments={}, truth=truth)
        self.obs.after(event, value, server_requests=1, m2_hit=False)
        return event

    def test_same_batch_repeat_did_not_see_the_first_result_when_deciding(self):
        context = self.decision()
        self.call(context)
        second = self.call(context)
        self.assertTrue(second['repeat'])
        self.assertTrue(second['same_decision_repeat'])
        self.assertFalse(second['tool_result_visible'])

    def test_visible_repeat_and_changed_truth_are_separate(self):
        self.call(self.decision())
        later = self.decision(step=1, published={self.identity: {'shown_earlier': True}})
        event = self.call(later, truth=lambda *_: {'ok': True, 'value': 20})
        self.assertTrue(event['tool_result_visible'])
        self.assertTrue(event['published'])
        self.assertTrue(event['server_value_changed'])
        self.assertFalse(event['returned_value_changed'])
        self.assertEqual(self.obs.result()['repeat_read_rate'], .5)

    def test_compaction_and_agent_handoff_remove_tool_visibility(self):
        self.call(self.decision())
        event = self.call(self.decision(turn=1, compact=True))
        self.assertFalse(event['tool_result_visible'])
        event = self.call(self.decision(turn=2, speaker='b'))
        self.assertTrue(event['cross_agent'])
        self.assertFalse(event['tool_result_visible'])

    def test_failed_truth_is_unknown_not_unchanged(self):
        self.call(self.decision())
        event = self.call(self.decision(step=1), truth=lambda *_: {'ok': False, 'error_code': 'unauthorized'})
        self.assertIsNone(event['server_value_changed'])
        self.assertEqual(event['truth_status'], 'unauthorized')

    def test_missing_observation_is_not_zero(self):
        from scripts.read_observation_report import summarize_group
        report = summarize_group([{'status': 'completed'}])
        self.assertIsNone(report['repeat_read_calls'])
        self.assertEqual(report['observation_missing_runs'], 1)

    def test_bare_is_not_mislabeled_as_the_m2_ablation(self):
        from scripts.read_observation_report import label
        self.assertEqual(label({'method': 'bare', 'policy': {'arm': 'bare',
                              'disabled_modules': ['M1', 'M2', 'M3', 'M4']}}), 'bare')

    def test_simulator_prefilled_answers_do_not_become_accuracy(self):
        from scripts.read_observation_report import summarize_group
        row = {'model': 'simulated', 'status': 'completed',
               'oracle': {'overlay': {'answers': 2, 'answers_ok': 2}}}
        self.assertIsNone(summarize_group([row])['audit_and_answers']['wrong_answers'])

    def test_experiment_plan_uses_policy_files_and_defaults_to_no_model_calls(self):
        from scripts.read_experiments import plan
        from types import SimpleNamespace
        from pathlib import Path
        args = SimpleNamespace(experiment='m2', suite='main', model='test',
                               workers=1, repeats=3, seed=1, results_root=Path('/tmp/test'),
                               execute=False)
        commands = plan(args)
        self.assertEqual([arm for arm, _ in commands], ['selective', 'no_m2'])
        for _, command in commands:
            self.assertIn('--ours-policy-file', command)
            self.assertIn('--observe-reads', command)
            self.assertIn('--dry-run', command)


class FullDisclosure(unittest.TestCase):
    def test_all_removes_selection_and_caps_but_keeps_scope_and_current_turn_rules(self):
        class FakeRuntime:
            supports_meta = True
            def iter_valid_reads(self):
                return iter((json.dumps([scope, 'read', {'id': i}]), {'long': 'x'*200, 'i': i})
                            for scope, i in [('s', 1), ('s', 2), ('other', 3), ('s', 4)])
        shown = {json.dumps(['s', 'read', {'id': 4}])}
        args = (FakeRuntime(), 's', 1, shown, {})
        self.assertEqual(collect_replacements(*args, limit=1, full_max_bytes=1)[0], [])
        items, used, ids = collect_replacements(*args, limit=1, full_max_bytes=1,
                                                question='unrelated', disclose_all=True)
        self.assertEqual(len(items), 2)
        self.assertGreater(used, 1)
        self.assertEqual(items[0]['values']['long'], 'x'*200)
        self.assertNotIn('_omitted', items[0]['values'])

    def test_main_preset_and_ablation_are_distinct(self):
        self.assertFalse(resolve('unified_team')['publish'].get('disclose_all', False))
        self.assertEqual(resolve('unified_team')['session']['confirm_sign_in'], 'never')
        with self.assertRaises(ValueError):
            resolve({'base': 'unified_team', 'overrides': {'publish': {'disclose_all': True}}})


if __name__ == '__main__':
    unittest.main()


class AvoidableRepeat(unittest.TestCase):
    """E2 splits total reads into kept-after-dedup and avoidable repeat.

    The rule has to give a number on ``bare`` above all -- that is the arm the
    motivation is measured on -- so it cannot be "would this arm's cache have
    served it": bare keeps no read store, and the answer would be a flat zero
    on exactly the two arms that matter.
    """

    LEDGER = {"read-a": (0, 0)}

    def test_a_plain_repeat_under_the_same_conditions_is_avoidable(self):
        self.assertTrue(avoidable_repeat(self.LEDGER, "read-a", 0, 0, False))

    def test_a_first_read_is_not_a_repeat(self):
        self.assertFalse(avoidable_repeat(self.LEDGER, "read-b", 0, 0, False))

    def test_a_requested_recheck_is_kept(self):
        self.assertFalse(avoidable_repeat(self.LEDGER, "read-a", 0, 0, True))

    def test_a_changed_authorization_is_kept(self):
        self.assertFalse(avoidable_repeat(self.LEDGER, "read-a", 1, 0, False))

    def test_a_changed_world_is_kept(self):
        self.assertFalse(avoidable_repeat(self.LEDGER, "read-a", 0, 1, False))

    def test_both_runtimes_carry_the_epochs_the_rule_reads(self):
        """Neither epoch may quietly become a default of 0 on some arm."""
        from exp_core.runtime import Runtime
        from exp_core.scheduler import Scheduler
        from exp_core.scheduler_policy import resolve
        for runtime in (Runtime(), Scheduler(resolve("unified_team"))):
            for field in ("auth_epoch", "data_epoch"):
                self.assertIsInstance(getattr(runtime, field), int,
                                      f"{type(runtime).__name__}.{field}")
