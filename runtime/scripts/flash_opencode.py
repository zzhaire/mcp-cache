#!/usr/bin/env python3
"""OpenCode C1 transport. The local OpenCode configuration supplies the provider.

The adapter keeps the task tools in the prompt, disables harness tools, and
sums usage over all steps, including cached input and reasoning. It accepts
only complete, unambiguous call blocks when decoding DSML.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT_S = 280  # the framework kills the group at 300 s; give up first
WITH_VALUE = {
    "-C",
    "-m",
    "-o",
    "--output-schema",
    "--sandbox",
    "--disallowed-tool",
    "--disable",
    "-c",
    "--model",
    "--effort",
}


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


_BAR = r"[｜|]+"
_TAG = rf"{_BAR}\s*DSML\s*{_BAR}\s*"
# An invoke tag may carry attributes besides its name (``string``, and the
# whole argument object as ``arguments="{\"k\": 1}"``) and may close itself.
_INVOKE = re.compile(
    rf'<{_TAG}invoke\s+name="([^"]+)"((?:\s+[\w-]+="(?:[^"\\]|\\.)*")*)\s*'
    rf"(?:/>|>(.*?)</{_TAG}invoke\s*>)",
    re.S,
)
_ATTR = re.compile(r'([\w-]+)="((?:[^"\\]|\\.)*)"')
_PARAM = re.compile(
    rf'<{_TAG}parameter\s+name="([^"]+)"\s+string="(true|false)"\s*>(.*?)</{_TAG}parameter\s*>',
    re.S,
)
# A closing parameter tag with no opening one: DeepSeek leaves it after an
# argument object it wrote straight into the invoke.
_STRAY_CLOSE = re.compile(rf"</{_TAG}parameter\s*>")
_WRAPPER = re.compile(rf"</?{_TAG}(?:function_)?calls\s*>")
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


def main(argv):
    flags = parse_argv(argv)
    model = (flags.get("-m") or flags.get("--model") or ["unknown"])[0]
    workdir = Path((flags.get("-C") or [tempfile.gettempdir()])[0])
    schema_path = (flags.get("--output-schema") or [None])[0]
    schema = json.loads(Path(schema_path).read_text()) if schema_path else {}
    prompt = sys.stdin.read()
    instruction = (
        "Reply with one JSON object and nothing else. It must "
        "validate against this JSON Schema:\n" + json.dumps(schema, ensure_ascii=False)
    )

    if model != "DeepSeek-V4.1-Flash":
        return fail("Flash-only development route")
    env = dict(
        os.environ,
        XDG_DATA_HOME=str(workdir / "data"),
        XDG_STATE_HOME=str(workdir / "state"),
        XDG_CACHE_HOME=str(workdir / "cache"),
        OPENCODE_CONFIG_CONTENT=json.dumps(
            {
                "tools": {"*": False},
                "permission": {"*": "deny"},
                "autoupdate": False,
                "share": "disabled",
                "plugin": [],
            }
        ),
    )
    binary = os.environ.get("PARATERA_OPENCODE_BIN") or "opencode"
    command = [
        binary,
        "run",
        "--format",
        "json",
        "--pure",
        "-m",
        f"paratera/{model}",
        "--dir",
        str(workdir),
    ]
    try:
        done = subprocess.run(
            command,
            input=instruction + "\n\n" + prompt,
            env=env,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            cwd=workdir,
        )
    except subprocess.TimeoutExpired:
        return fail(f"opencode timed out after {TIMEOUT_S} s")
    except FileNotFoundError:
        return fail("opencode not found on PATH")

    texts, errors, steps = [], [], 0
    usage = {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_output_tokens": 0,
    }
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
            text = json.dumps(
                {"calls": calls, "done": False, "answer": ""}, ensure_ascii=False
            )
        event({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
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
