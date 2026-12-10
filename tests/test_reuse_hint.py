"""``reuse_hint``: the sentence that makes the baseline B0-P.

Every arm, the baseline included, is told in the preamble not to call a tool
again when the conversation already shows that exact result. So part of the
baseline's reuse comes from being told to, not from the agent choosing to,
and the arm that leaves the sentence out is what separates the two. In the
vocabulary of the 2026-12-09 review the baseline as it stands is B0-P; the arm
without the sentence is B0, and it has never been run.

It used to be the environment variable MCP_NO_REUSE_HINT, read once at import
and recorded nowhere: a run made with it looks exactly like a run made
without it. These tests pin the replacement - a lab option that lands in the
row and in the run configuration hash.
"""
import glob
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from exp_core import matrix, runner  # noqa: E402
from exp_core.lab.harness import load_tasks  # noqa: E402
from exp_core.lab.selfcheck import SEED, scripted_agent  # noqa: E402
from test_matrix import load_cases  # noqa: E402

TASK = "ho-accounts-1"
SENTENCE = "do not call it again unless you have evidence"


def preambles(**lab_options):
    """``(row, [preamble])`` of one scripted run, the preamble kept whole."""
    task = load_tasks()[TASK]
    inner, shown = scripted_agent(task), []

    def generate(model, context, trace, *args, **kwargs):
        shown.append(context.split("Conversation:\n", 1)[0])
        return inner(model, context, trace, *args, **kwargs)

    with tempfile.TemporaryDirectory() as temp:
        with mock.patch.object(runner, "generate", generate), mock.patch("builtins.print"):
            runner.run_task("lab", TASK, "scripted", "ours", Path(temp), max_steps=8,
                            policy={"scheduler": "unified_team"}, case_id=TASK,
                            case_split="dev", seed=SEED, lab_options=lab_options or None)
        row = json.loads(Path(glob.glob(f"{temp}/*.result.json")[0]).read_text())
    return row, shown


class ReuseHint(unittest.TestCase):
    def test_every_step_is_told_not_to_repeat_a_read_by_default(self):
        row, shown = preambles()
        self.assertTrue(shown)
        self.assertTrue(all(SENTENCE in text for text in shown))
        self.assertIs(row["lab_options"]["reuse_hint"], True)

    def test_the_b0_arm_leaves_the_sentence_out_of_every_step(self):
        row, shown = preambles(reuse_hint=False)
        self.assertTrue(shown)
        self.assertFalse(any(SENTENCE in text for text in shown))
        self.assertIs(row["lab_options"]["reuse_hint"], False)

    def test_nothing_else_about_the_preamble_moves(self):
        """Only that one sentence differs, so the arms stay comparable."""
        _, with_hint = preambles()
        _, without = preambles(reuse_hint=False)
        self.assertEqual(len(with_hint), len(without))
        for here, there in zip(with_hint, without):
            self.assertEqual(here.replace(runner.REUSE_HINT, ""), there)

    def test_the_run_configuration_hash_tells_the_two_apart(self):
        """A B0 run must not resume from, or pair with, a B0-P one."""
        cases, settings = load_cases()[:1], {
            "model": "m", "max_steps": 8, "delay_ms": 0, "jitter_ms": 0,
            "seed": 1, "workers": 1}
        hashes = set()
        for state in ("on", "off"):
            jobs = matrix.build_jobs(cases, ["bare"], code_sha="c", suite_sha256="s",
                                     execution_settings={**settings, "reuse_hint": state})
            hashes.add(jobs[0]["run_config_sha256"])
        self.assertEqual(len(hashes), 2)


if __name__ == "__main__":
    unittest.main()
