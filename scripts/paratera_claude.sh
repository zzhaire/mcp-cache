#!/bin/sh
# Claude Code against Paratera (the C2 group: Claude Code + DeepSeek-V4.1-Flash).
# Point `claude_cli` at this file. The work -- a cleared environment and the
# text-to-structured-output fallback -- is in paratera_claude.py, run with the
# repository's interpreter because it validates with jsonschema.
here=$(cd "$(dirname "$0")/.." && pwd)
exec "$here/.venv/bin/python" "$here/scripts/paratera_claude.py" "$@"
