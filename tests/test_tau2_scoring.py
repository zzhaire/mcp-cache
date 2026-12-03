"""tau2 oracle must apply every reward_basis component, as tau2's default ALL does.

Drives the real worker in the configured tau2 environment; skipped where that
environment is not installed.
"""
import json
import os
from pathlib import Path
import subprocess
import unittest

from exp_core.settings import DATA, ROOT, TAU2_PYTHON, TAU2_ROOT

TASKS = json.loads((DATA / "tau2-tasks.json").read_text())


def available():
    if not Path(TAU2_PYTHON).is_file() or not (TAU2_ROOT / "data").is_dir():
        return False
    probe = subprocess.run([TAU2_PYTHON, "-c", "import tau2"], capture_output=True)
    return probe.returncode == 0


class Worker:
    def __init__(self, task_id):
        env = dict(os.environ, TAU2_DATA_DIR=str(TAU2_ROOT / "data"))
        self.process = subprocess.Popen(
            [TAU2_PYTHON, "-m", "exp_core.adapters.tau2_worker"], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env, cwd=ROOT)
        self.info = self.send({"action": "init", "id": task_id})

    def send(self, command):
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())["value"]

    def close(self):
        self.send({"action": "close"})
        self.process.stdin.close()
        self.process.wait(timeout=60)
        self.process.stdout.close()


def golden(task):
    return task["evaluation_criteria"].get("actions") or []


@unittest.skipUnless(available(), "tau2 environment not installed")
class Tau2Scoring(unittest.TestCase):
    def test_action_basis_rejects_empty_run_and_accepts_golden_actions(self):
        tasks = [t for t in TASKS if "ACTION" in t["evaluation_criteria"]["reward_basis"]]
        self.assertTrue(tasks)
        for task in tasks:
            with self.subTest(task=task["id"]):
                worker = Worker(task["id"])
                try:
                    empty = worker.send({"action": "oracle"})
                    # The environment alone is already in its expected final state.
                    self.assertEqual(empty["env_reward"], 1.0)
                    self.assertFalse(empty["success"])
                    for action in golden(task):
                        worker.send({"action": "call", "name": action["name"],
                                     "arguments": action["arguments"]})
                    done = worker.send({"action": "oracle"})
                    self.assertTrue(done["success"], done.get("action_checks"))
                finally:
                    worker.close()

    def test_env_only_tasks_keep_environment_reward(self):
        task = next(t for t in TASKS
                    if t["evaluation_criteria"]["reward_basis"] == ["ENV_ASSERTION"])
        worker = Worker(task["id"])
        try:
            empty = worker.send({"action": "oracle"})
            self.assertEqual(empty["reward"], empty["env_reward"])
            self.assertEqual(empty["reward_basis"], ["ENV_ASSERTION"])
        finally:
            worker.close()


if __name__ == "__main__":
    unittest.main()
