"""Claude Code against Paratera's Anthropic-compatible endpoint (the C2 group:
Claude Code + DeepSeek-V4.1-Flash). Launched by scripts/paratera_claude.sh,
which is what `claude_cli` points at.

Two things stand between the stock CLI and a usable run, and this program
handles both without touching exp_core (so code_sha256 is unchanged, like
scripts/deepseek_cli.py):

1. The environment is cleared. Inside the Claude desktop app the shell carries
   the host's own sign-in, which the CLI prefers over ANTHROPIC_AUTH_TOKEN;
   passed through, that token goes to Paratera and every call is a 401.

2. Structured output arriving as text. The framework asks the CLI for
   ``--json-schema``; the CLI then expects the model to call its
   ``StructuredOutput`` tool. DeepSeek sometimes writes the very same JSON as
   plain text instead, the CLI's one reminder does not change that, and the
   result carries no ``structured_output`` -- the framework reads that as
   "Model produced no structured final output" and the run errors. The Codex
   backend always answers this way (text constrained by --output-schema), so
   the text is taken as the answer here too, but only when it is exactly one
   JSON object (optionally inside a code fence, the same allowance
   exp_core.model._strip_fence gives Codex) that validates against the schema
   the framework passed. Anything else is left untouched and fails as before.
   A repaired result is marked ``structured_output_source: "text_fallback"``;
   the trace keeps raw events, so the repairs can be counted afterwards.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
MARK = "text_fallback"


def load_env(path):
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def strip_fence(text):
    value = text.strip()
    if not value.startswith("```"):
        return value
    body = value.split("\n", 1)[1] if "\n" in value else ""
    if body.rstrip().endswith("```"):
        body = body.rstrip()[:-3]
    return body.strip()


def schema_from(argv):
    if "--json-schema" in argv:
        index = argv.index("--json-schema")
        if index + 1 < len(argv):
            return json.loads(argv[index + 1])
    return None


def repaired(event, schema):
    """The result event with the text answer promoted, or None."""
    if (schema is None or event.get("type") != "result" or event.get("is_error")
            or event.get("structured_output") is not None):
        return None
    text = event.get("result")
    if not isinstance(text, str):
        return None
    try:
        value = json.loads(strip_fence(text))
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    try:
        jsonschema.validate(value, schema)
    except jsonschema.ValidationError:
        return None
    return {**event, "structured_output": value, "structured_output_source": MARK}


def main(argv):
    secrets = load_env(ROOT / "configs" / "paratera.env")
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", ""),
        "TMPDIR": os.environ.get("TMPDIR", "/tmp"),
        "LANG": os.environ.get("LANG", "en_US.UTF-8"),
        "ANTHROPIC_BASE_URL": secrets["PARATERA_BASE_URL"],
        "ANTHROPIC_AUTH_TOKEN": secrets["PARATERA_API_KEY"],
        "CLAUDE_CODE_AUTO_MODE_SERVER": "0",
        "DISABLE_TELEMETRY": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    binary = os.environ.get("PARATERA_CLAUDE_BIN",
                            str(Path.home() / ".local" / "bin" / "claude"))
    schema = schema_from(argv)
    # stdin and stderr pass straight through; only stdout is rewritten.
    process = subprocess.run([binary, *argv], env=env, stdout=subprocess.PIPE)
    out = sys.stdout
    for line in process.stdout.decode("utf-8", "replace").splitlines(keepends=True):
        if line.startswith("{"):
            try:
                event = json.loads(line)
            except ValueError:
                event = None
            fixed = repaired(event, schema) if isinstance(event, dict) else None
            if fixed is not None:
                out.write(json.dumps(fixed) + "\n")
                continue
        out.write(line)
    out.flush()
    return process.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
