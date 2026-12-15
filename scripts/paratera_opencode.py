#!/usr/bin/env python3
"""OpenCode against Paratera, speaking the exec-backend CLI contract (the C1
group: OpenCode + DeepSeek-V4.1-Flash).

The framework never calls a model API: it spawns a CLI and has three backends
(``exp_core/model.py``'s ``BACKENDS``). OpenCode is not one of them, so -- like
``scripts/deepseek_cli.py`` -- this program stands where ``traex`` stood: it
takes the argv ``build_command("traex", ...)`` produces, reads the prompt on
stdin, and prints JSONL holding exactly one ``turn.completed``. Living in
``scripts/`` it leaves ``code_sha256`` unchanged. Unlike ``deepseek_cli.py`` it
does not call the endpoint itself: ``opencode run`` does, with OpenCode's own
system prompt, which is the point of the group.

Usage: configs/environment.paratera-opencode.json ->
  "model_backend": "traex",
  "model_cli": "/absolute/path/to/scripts/paratera_opencode.sh"
The key is read from configs/paratera.env (git-ignored).

What it does, and why:

* OpenCode's own tools are switched off (``"tools": {"*": false}``). The task
  tools exist only as text in the prompt, as with every backend; OpenCode's
  bash/edit/read tools are not part of the task.
* OpenCode has no ``--output-schema``. The schema the framework wrote is put
  in front of the prompt as an instruction, the same sentence
  ``deepseek_cli.py`` uses, and the reply text is handed back as the visible
  message; ``exp_core.model.parse_answer`` parses it exactly as it parses a
  Codex reply (code fences allowed, nothing else repaired).
* Usage. OpenCode reports ``input`` WITHOUT cache reads/writes and ``output``
  WITHOUT reasoning. The normalized count is ``input_tokens`` = the whole prompt, cache hits included,
  and ``output_tokens`` including reasoning, so both are added back up. A run
  with several steps (the model retrying after a refused tool) is billed for
  every step, so every step is summed.
* The environment is cleared and OpenCode's data directory is per call, so
  the user's own OpenCode sessions and the parallel arms never share state.
* DeepSeek's own tool-call markup ("DSML") arriving as text. With OpenCode's
  tools off the request declares none, and DeepSeek-V4.1-Flash then writes
  the call it wanted to make in its native markup as the reply, e.g.
      <｜｜DSML｜｜ invoke name="create_ticket">
      <｜｜DSML｜｜ parameter name="arguments" string="false">{...}</｜｜DSML｜｜ parameter>
  (3 of 10 calls in the 2026-12-12 probe; the Codex and Claude Code groups,
  whose CLIs declare tools, saw it about once in 150). This is the same thing
  ``exp_core.model.normalize_claude`` already takes at its word for Claude --
  a task tool invoked as if it were native becomes the reply's ``calls`` --
  in DeepSeek's spelling, so it is converted the same way:
  ``{"calls": [...], "done": false, "answer": ""}``. Only a text that is
  nothing but well-formed invoke blocks is converted; any prose, a broken
  block or an argument that does not decode leaves the text as it was, to
  fail as before. A converted reply is followed by a
  ``{"type": "dsml_calls_converted", "count": n}`` event, kept in the trace.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT_S = 280  # the framework kills the group at 300 s; give up first
WITH_VALUE = {"-C", "-m", "-o", "--output-schema", "--sandbox",
              "--disallowed-tool", "--disable", "-c", "--model", "--effort"}


def parse_argv(argv):
    out, i = {}, 0
    while i < len(argv):
        if argv[i] in WITH_VALUE and i + 1 < len(argv):
            out.setdefault(argv[i], []).append(argv[i + 1])
            i += 2
        else:
            i += 1
    return out


def event(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def fail(reason):
    """One reason the framework collects (see deepseek_cli.fail)."""
    event({"type": "error", "message": reason})
    print(reason, file=sys.stderr)
    return 1


def load_env(path):
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


_BAR = r"[｜|]+"
_TAG = rf"{_BAR}\s*DSML\s*{_BAR}\s*"
# An invoke tag may carry attributes besides its name (``string``, and the
# whole argument object as ``arguments="{\"k\": 1}"``) and may close itself.
_INVOKE = re.compile(
    rf'<{_TAG}invoke\s+name="([^"]+)"((?:\s+[\w-]+="(?:[^"\\]|\\.)*")*)\s*'
    rf'(?:/>|>(.*?)</{_TAG}invoke\s*>)', re.S)
_ATTR = re.compile(r'([\w-]+)="((?:[^"\\]|\\.)*)"')
_PARAM = re.compile(
    rf'<{_TAG}parameter\s+name="([^"]+)"\s+string="(true|false)"\s*>(.*?)</{_TAG}parameter\s*>', re.S)
# A closing parameter tag with no opening one: DeepSeek leaves it after an
# argument object it wrote straight into the invoke.
_STRAY_CLOSE = re.compile(rf'</{_TAG}parameter\s*>')
_WRAPPER = re.compile(rf'</?{_TAG}(?:function_)?calls\s*>')
_WRAPPING_NAMES = ("arguments", "parameters")


def _object(raw):
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def dsml_calls(text):
    """The task calls a pure-DSML reply asks for, or None (see module doc).

    Three spellings of one invoke are read, each with a single reading:
      1. parameter blocks, one per argument (DeepSeek's native form), or one
         ``arguments``/``parameters`` object beside an optional ``name``;
      2. the argument object written straight into the invoke, optionally
         followed by a stray ``</parameter>`` (``string="..."`` on the invoke
         tolerated): ``<invoke name="x">{"k": 1}</parameter></invoke>``;
      3. the argument object as an ``arguments`` attribute, the tag closed or
         self-closing: ``<invoke name="x" arguments="{\\"k\\": 1}" />``.
    Anything else in an invoke -- text beside parameter blocks, an attribute
    other than these, an argument that does not decode to an object -- and
    the whole reply is left alone.
    """
    if "DSML" not in text:
        return None
    calls = []
    for name, attr_text, body in _INVOKE.findall(text):
        attrs = dict(_ATTR.findall(attr_text))
        if set(attrs) - {"string", "arguments"}:
            return None
        if "arguments" in attrs:  # spelling 3
            try:
                arguments = _object(json.loads('"' + attrs["arguments"] + '"'))
            except ValueError:
                return None
            if arguments is None or _STRAY_CLOSE.sub("", body).strip():
                return None
            calls.append({"name": name, "arguments": arguments})
            continue
        if not _PARAM.search(body):  # spelling 2, or no argument at all
            inline = _STRAY_CLOSE.sub("", body).strip()
            arguments = _object(inline) if inline else {}
            if arguments is None:
                return None
            calls.append({"name": name, "arguments": arguments})
            continue
        if "string" in attrs:
            return None  # an invoke-level value beside parameter blocks
        params = _PARAM.findall(body)
        if _PARAM.sub("", body).strip():
            return None  # something in the block that is not a parameter
        values = {}
        for key, is_string, raw in params:
            if is_string == "true":
                values[key] = raw
            else:
                try:
                    values[key] = json.loads(raw)
                except ValueError:
                    return None
        # The model sometimes spells the reply's own call object -- a "name"
        # and an "arguments" object -- as the parameters; otherwise each
        # parameter is one argument, which is DeepSeek's native form.
        wrapped = [k for k in _WRAPPING_NAMES if isinstance(values.get(k), dict)]
        if wrapped and set(values) <= {wrapped[0], "name"}:
            if values.get("name", name) != name:
                return None
            arguments = values[wrapped[0]]
        else:
            arguments = values
        calls.append({"name": name, "arguments": arguments})
    if not calls:
        return None
    rest = _WRAPPER.sub("", _INVOKE.sub("", text))
    if rest.strip():
        return None  # prose or a broken block around the calls
    return calls


def config(model, base_url):
    return {
        "$schema": "https://opencode.ai/config.json",
        "provider": {"paratera": {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Paratera",
            "options": {"baseURL": f"{base_url.rstrip('/')}/v1",
                        "apiKey": "{env:PARATERA_API_KEY}"},
            "models": {model: {"name": model}},
        }},
        "tools": {"*": False},
        "autoupdate": False,
        "share": "disabled",
    }


def main(argv):
    flags = parse_argv(argv)
    model = (flags.get("-m") or flags.get("--model") or ["unknown"])[0]
    workdir = Path((flags.get("-C") or [tempfile.gettempdir()])[0])
    schema_path = (flags.get("--output-schema") or [None])[0]
    schema = json.loads(Path(schema_path).read_text()) if schema_path else {}
    prompt = sys.stdin.read()
    instruction = ("Reply with one JSON object and nothing else. It must "
                   "validate against this JSON Schema:\n"
                   + json.dumps(schema, ensure_ascii=False))

    secrets = load_env(ROOT / "configs" / "paratera.env")
    config_path = workdir / "opencode-relay.json"
    config_path.write_text(json.dumps(config(model, secrets["PARATERA_BASE_URL"])))
    data_home = workdir / "opencode-data"
    data_home.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "LANG": os.environ.get("LANG", "en_US.UTF-8"),
        "PARATERA_API_KEY": secrets["PARATERA_API_KEY"],
        "OPENCODE_CONFIG": str(config_path),
        "XDG_DATA_HOME": str(data_home),
    }
    binary = os.environ.get("PARATERA_OPENCODE_BIN") or "opencode"
    command = [binary, "run", "--format", "json", "--pure",
               "-m", f"paratera/{model}", "--dir", str(workdir)]
    try:
        done = subprocess.run(command, input=instruction + "\n\n" + prompt,
                              env=env, capture_output=True, text=True,
                              timeout=TIMEOUT_S, cwd=workdir)
    except subprocess.TimeoutExpired:
        return fail(f"opencode timed out after {TIMEOUT_S} s")
    except FileNotFoundError:
        return fail("opencode not found on PATH")

    texts, errors, steps = [], [], 0
    usage = {"input_tokens": 0, "cached_input_tokens": 0,
             "cache_write_input_tokens": 0, "output_tokens": 0,
             "reasoning_output_tokens": 0}
    for line in (done.stdout or "").splitlines():
        if not line.startswith("{"):
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        part = item.get("part") or {}
        kind = item.get("type")
        if kind == "text" and part.get("text"):
            texts.append(part["text"])
        elif kind == "error":
            errors.append(json.dumps(item.get("error") or item, ensure_ascii=False)[:400])
        elif kind == "step_finish":
            steps += 1
            tokens = part.get("tokens") or {}
            if tokens.get("input") is None:
                usage["input_usage_missing"] = True
            cache = tokens.get("cache") or {}
            read, write = cache.get("read") or 0, cache.get("write") or 0
            reasoning = tokens.get("reasoning") or 0
            usage["input_tokens"] += (tokens.get("input") or 0) + read + write
            usage["cached_input_tokens"] += read
            usage["cache_write_input_tokens"] += write
            usage["output_tokens"] += (tokens.get("output") or 0) + reasoning
            usage["reasoning_output_tokens"] += reasoning
    if errors or done.returncode or not steps:
        said = "; ".join(errors) or (done.stderr or "").strip()[-400:]
        return fail(f"opencode exit {done.returncode}: {said or 'no step finished'}")
    for text in texts:
        calls = dsml_calls(text)
        if calls is not None:
            text = json.dumps({"calls": calls, "done": False, "answer": ""},
                              ensure_ascii=False)
        event({"type": "item.completed",
               "item": {"type": "agent_message", "text": text}})
        if calls is not None:
            event({"type": "dsml_calls_converted", "count": len(calls)})
    usage["opencode_steps"] = steps
    event({"type": "turn.completed", "usage": usage})
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except BaseException as unexpected:  # noqa: BLE001 - last resort
        raise SystemExit(fail(f"{type(unexpected).__name__}: {unexpected}"))
