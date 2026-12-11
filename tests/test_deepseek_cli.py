"""The shim is only useful if it speaks the contract exactly.

Every test here drives it with the argv ``build_command`` really produces, so
a change to that function breaks these rather than a 432-run smoke.
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import deepseek_cli
from exp_core.model import SCHEMA, build_command, parse_answer

ANSWER = {"calls": [], "done": True, "answer": "done"}
REPLY = {"choices": [{"message": {"content": json.dumps(ANSWER)}}],
         "usage": {"prompt_tokens": 18092, "prompt_cache_hit_tokens": 6400,
                   "prompt_cache_miss_tokens": 11692, "completion_tokens": 92,
                   "completion_tokens_details": {"reasoning_tokens": 41}}}


class Reply:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def run_shim(reply=REPLY, prompt="what is the balance?", env=None):
    """Drive the shim exactly as the framework would, and collect stdout."""
    work = Path(tempfile.mkdtemp())
    (work / "schema.json").write_text(json.dumps(SCHEMA))
    command, _ = build_command("traex", "DeepSeek-V4.1-Flash", work, SCHEMA)
    out = io.StringIO()
    environ = {"DEEPSEEK_API_KEY": "test-key", **(env or {})}
    with mock.patch.dict("os.environ", environ, clear=False), \
            mock.patch.object(deepseek_cli.urllib.request, "urlopen",
                              return_value=Reply(reply)) as opened, \
            mock.patch.object(sys, "stdin", io.StringIO(prompt)), \
            redirect_stdout(out):
        code = deepseek_cli.main(command[1:])
    events = [json.loads(line) for line in out.getvalue().splitlines()
              if line.startswith("{")]
    return code, events, work, opened


class Contract(unittest.TestCase):
    def test_it_reads_the_argv_the_framework_really_builds(self):
        """Not a hand-written argv: the one build_command emits today."""
        code, events, work, opened = run_shim()
        self.assertEqual(code, 0)
        # -o and --output-schema were found, so the answer landed where the
        # framework will look for it.
        self.assertEqual(json.loads((work / "answer.json").read_text()), ANSWER)
        sent = json.loads(opened.call_args[0][0].data)
        self.assertEqual(sent["model"], "DeepSeek-V4.1-Flash")
        self.assertEqual(sent["messages"][-1]["content"], "what is the balance?")

    def test_exactly_one_usage_event(self):
        """Zero or two is 'Missing or ambiguous actual model usage'."""
        _, events, _, _ = run_shim()
        self.assertEqual(
            len([e for e in events if e.get("type") == "turn.completed"]), 1)

    def test_what_it_writes_is_what_the_framework_can_parse(self):
        """The real parser, on the real file, with the real events."""
        _, events, work, _ = run_shim()
        self.assertEqual(parse_answer(work / "answer.json", events), ANSWER)

    def test_the_visible_message_is_recorded_as_a_fallback(self):
        """An empty answer file must still parse, as it does for the CLIs."""
        _, events, work, _ = run_shim()
        (work / "answer.json").write_text("")
        self.assertEqual(parse_answer(work / "answer.json", events), ANSWER)

    def test_a_cache_hit_is_reported_not_zeroed(self):
        """cached_input_tokens is subtracted in the frozen token metric, so a
        silent zero does not fail -- it inflates the headline number."""
        _, events, _, _ = run_shim()
        usage = [e for e in events if e.get("type") == "turn.completed"][0]["usage"]
        self.assertEqual(usage["cached_input_tokens"], 6400)
        # input_tokens counts the whole prompt, hits included, the way codex
        # reports it -- not just the miss.
        self.assertEqual(usage["input_tokens"], 18092)
        self.assertEqual(usage["output_tokens"], 92)
        self.assertEqual(usage["reasoning_output_tokens"], 41)

    def test_hit_and_miss_add_up_when_no_total_is_given(self):
        reply = json.loads(json.dumps(REPLY))
        del reply["usage"]["prompt_tokens"]
        _, events, _, _ = run_shim(reply)
        usage = [e for e in events if e.get("type") == "turn.completed"][0]["usage"]
        self.assertEqual(usage["input_tokens"], 6400 + 11692)

    def test_a_provider_that_reports_no_cache_still_runs(self):
        reply = {"choices": REPLY["choices"],
                 "usage": {"prompt_tokens": 500, "completion_tokens": 10}}
        _, events, _, _ = run_shim(reply)
        usage = [e for e in events if e.get("type") == "turn.completed"][0]["usage"]
        self.assertEqual((usage["input_tokens"], usage["cached_input_tokens"]),
                         (500, 0))

    def test_a_missing_key_says_which_variable(self):
        code, events, _, _ = run_shim(env={"DEEPSEEK_API_KEY": ""})
        self.assertEqual(code, 1)
        self.assertIn("DEEPSEEK_API_KEY", self.only_error(events))

    def test_the_placeholder_is_named_rather_than_sent(self):
        """The endpoint's answer to a placeholder is "api key is invalid",
        which does not say which mistake was made."""
        code, events, _, opened = run_shim(env={"DEEPSEEK_API_KEY": "在这里粘贴你的key"})
        self.assertEqual(code, 1)
        self.assertIn("非 ASCII", self.only_error(events))
        opened.assert_not_called()

    def only_error(self, events):
        """The framework keeps stdout events of type "error" and stderr lines
        starting with "Error:"; anything else is dropped, so a reason in any
        other shape never reaches the result row."""
        errors = [e for e in events if e.get("type") == "error"]
        self.assertEqual(len(errors), 1, "失败时应当恰好有一条 error 事件")
        # A failed call must not also claim a turn: that would be read as usage.
        self.assertEqual(
            [e for e in events if e.get("type") == "turn.completed"], [])
        return errors[0]["message"]

    def test_an_http_failure_reaches_the_result_row(self):
        import urllib.error
        problem = urllib.error.HTTPError(
            "u", 401, "Unauthorized", {},
            io.BytesIO(b'{"error":{"message":"api key is invalid"}}'))
        with mock.patch.dict("os.environ", {"DEEPSEEK_API_KEY": "k"}, clear=False), \
                mock.patch.object(deepseek_cli.urllib.request, "urlopen",
                                  side_effect=problem), \
                mock.patch.object(sys, "stdin", io.StringIO("hi")):
            out = io.StringIO()
            with redirect_stdout(out):
                code = deepseek_cli.main(["-m", "X", "-o", "/dev/null"])
        self.assertEqual(code, 1)
        events = [json.loads(l) for l in out.getvalue().splitlines()
                  if l.startswith("{")]
        self.assertIn("401", self.only_error(events))
        self.assertIn("api key is invalid", self.only_error(events))

    def test_the_provider_id_can_differ_from_our_label(self):
        """Our label is DeepSeek-V4.1-Flash; the endpoint may want its own."""
        _, _, _, opened = run_shim(env={"DEEPSEEK_MODEL_ID": "deepseek-chat"})
        self.assertEqual(json.loads(opened.call_args[0][0].data)["model"],
                         "deepseek-chat")


if __name__ == "__main__":
    unittest.main()
