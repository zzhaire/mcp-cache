"""Smoke tests for the unbilled OpenCode transport and reviewed item rules."""

import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "experiments"), str(ROOT / "runtime/scripts")]

import flash_c1  # noqa: E402
import flash_opencode  # noqa: E402
from scoring.headers import header  # noqa: E402


class Protocol(unittest.TestCase):
    def test_header_is_conservative(self):
        self.assertEqual(header("Durations (s): 5: 2; 6: 4."), "Durations (s): [5]=2, [6]=4.")
        self.assertEqual(header("5: 2; 6: 4."), "5: 2; 6: 4.")

    def test_reject_duplicate_keys(self):
        with self.assertRaises(ValueError):
            flash_c1.unambiguous([("name", "a"), ("name", "b")])

    def test_step_accounting(self):
        step = {
            "type": "step_finish",
            "part": {
                "tokens": {
                    "input": 10,
                    "output": 4,
                    "reasoning": 3,
                    "cache": {"read": 12, "write": 2},
                }
            },
        }
        reply = {"type": "text", "part": {"text": '{"calls":[],"done":true,"answer":"ok"}'}}
        process = subprocess.CompletedProcess(
            [], 0, "\n".join(map(json.dumps, [step, step, reply])), ""
        )
        buf = io.StringIO()
        with (
            patch.object(flash_opencode.subprocess, "run", return_value=process),
            patch.object(sys, "stdin", io.StringIO("test")),
            patch.object(sys, "stdout", buf),
        ):
            flash_opencode.main(["exec", "-m", "DeepSeek-V4.1-Flash", "-"])
        usage = json.loads(buf.getvalue().splitlines()[-1])["usage"]
        self.assertEqual((usage["input_tokens"], usage["output_tokens"]), (48, 14))
        self.assertEqual(usage["reasoning_output_tokens"], 6)


if __name__ == "__main__":
    unittest.main()
