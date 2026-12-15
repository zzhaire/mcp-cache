#!/bin/sh
# OpenCode against Paratera (the C1 group). Point `model_cli` at this file and
# run with backend traex; the work is in paratera_opencode.py.
here=$(cd "$(dirname "$0")/.." && pwd)
exec "$here/.venv/bin/python" "$here/scripts/paratera_opencode.py" "$@"
