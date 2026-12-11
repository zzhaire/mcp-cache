#!/usr/bin/env python3
"""Speak the exec-backend CLI contract to an OpenAI-compatible endpoint.

Why this exists. The framework never calls a model API: it spawns a CLI as a
subprocess, and there are only three (``exp_core/model.py``'s ``BACKENDS``).
DeepSeek-V4.1-Flash -- the model the v1 and v2 configs ran -- was served by
``traex``, which is not on every machine. So to run it elsewhere something has
to stand where ``traex`` stood and answer the way it did.

Why a separate program rather than a fourth backend. ``code_sha256`` covers
``run``, ``pyproject.toml`` and every ``.py`` under ``exp_core``,
``related_work``, ``ours`` and ``data`` -- not ``scripts/``. A new backend
inside ``exp_core`` would change that hash, which is the identity every
finished run is recorded under, so nothing already measured could be compared
against anything measured afterwards. A program the framework merely executes
changes nothing: it is as external as ``traex`` is.

What it must do, and where each requirement comes from:

* Accept, verbatim, the argv ``build_command("traex", ...)`` produces
  (``exp_core/model.py``). Unknown flags are tolerated rather than rejected,
  because that function may grow one and a crash here reads as a model error.
* Take the prompt on stdin, write the structured answer to ``-o``, and read the
  schema from ``--output-schema``.
* Print JSONL on stdout holding EXACTLY ONE ``turn.completed`` event. Zero or
  two is ``RuntimeError("Missing or ambiguous actual model usage")``, because
  the experiment refuses to estimate usage it did not observe.
* Report ``cached_input_tokens`` honestly. It is subtracted in the frozen token
  metric, so a zero where the provider did report a cache hit does not fail --
  it quietly inflates the headline number.

Configuration, all through the environment (the framework does not clear it):

  DEEPSEEK_API_KEY    required
  DEEPSEEK_BASE_URL   default https://api.deepseek.com
  DEEPSEEK_MODEL_ID   the provider's own id for the model, when it differs
                      from the label the experiment uses on ``-m``

Usage:
  configs/environment.local.json ->
    "model_backend": "traex",
    "model_cli": "/absolute/path/to/scripts/deepseek_cli.py"
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

# The framework kills the process group at 300 s, so give up first and let its
# own retry decide: a kill leaves no usage event and loses the reason.
TIMEOUT_S = 280
# Flags that carry a value, so a bare "--sandbox read-only" does not leave
# "read-only" to be mistaken for a positional argument.
WITH_VALUE = {"-C", "-m", "-o", "--output-schema", "--sandbox",
              "--disallowed-tool", "--disable", "-c", "--model", "--effort"}


def parse_argv(argv):
    """Pull out only what we need; tolerate everything else."""
    out, i = {}, 0
    while i < len(argv):
        token = argv[i]
        if token in WITH_VALUE and i + 1 < len(argv):
            out.setdefault(token, []).append(argv[i + 1])
            i += 2
            continue
        i += 1
    return out


def event(obj):
    """One JSONL line on stdout. Only lines starting with '{' are read."""
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def call_model(prompt, model, schema):
    base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise SystemExit("DEEPSEEK_API_KEY 没设。这个脚本不碰 key 以外的认证方式，"
                         "把 key 放进环境变量再跑。")
    # JSON mode needs the shape stated in the conversation, not just in a
    # response_format flag, and the word "json" present. The schema is the
    # experiment's own, so every backend is asked for the same object.
    instruction = ("Reply with one JSON object and nothing else. It must "
                   "validate against this JSON Schema:\n"
                   + json.dumps(schema, ensure_ascii=False))
    body = json.dumps({
        "model": os.environ.get("DEEPSEEK_MODEL_ID") or model,
        "messages": [{"role": "system", "content": instruction},
                     {"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "stream": False,
    }).encode()
    request = urllib.request.Request(
        f"{base}/chat/completions", data=body, method="POST",
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        return json.loads(response.read())


def usage_from(raw):
    """Map the provider's usage onto the shape the exec backend reports.

    ``input_tokens`` counts the whole prompt, cache hits included -- that is
    what codex reports and what the frozen metric subtracts from, so a
    provider that splits hit from miss has to be added back up, not passed
    through.
    """
    raw = raw or {}
    hit = raw.get("prompt_cache_hit_tokens")
    miss = raw.get("prompt_cache_miss_tokens")
    prompt = raw.get("prompt_tokens")
    if prompt is None and None not in (hit, miss):
        prompt = hit + miss
    details = raw.get("completion_tokens_details") or {}
    return {"input_tokens": prompt or 0,
            "cached_input_tokens": hit or 0,
            "cache_write_input_tokens": 0,
            "output_tokens": raw.get("completion_tokens") or 0,
            "reasoning_output_tokens": details.get("reasoning_tokens") or 0}


def main(argv=None):
    flags = parse_argv(list(sys.argv[1:] if argv is None else argv))
    model = (flags.get("-m") or flags.get("--model") or ["unknown"])[0]
    schema_path = (flags.get("--output-schema") or [None])[0]
    answer_path = (flags.get("-o") or [None])[0]
    schema = json.loads(Path(schema_path).read_text()) if schema_path else {}
    prompt = sys.stdin.read()

    try:
        reply = call_model(prompt, model, schema)
    except urllib.error.HTTPError as problem:
        detail = problem.read().decode("utf-8", "replace")[:400]
        print(f"HTTP {problem.code} from the endpoint: {detail}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError) as problem:
        print(f"endpoint unreachable: {problem}", file=sys.stderr)
        return 1

    choices = reply.get("choices") or [{}]
    text = ((choices[0].get("message") or {}).get("content") or "").strip()
    # Recorded as the visible final message too: parse_answer falls back to it
    # when the answer file is empty, which costs no extra model call.
    event({"type": "item.completed",
           "item": {"type": "agent_message", "text": text}})
    if answer_path:
        Path(answer_path).write_text(text)
    # Last, and once: this is the line the framework requires.
    event({"type": "turn.completed", "usage": usage_from(reply.get("usage"))})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
