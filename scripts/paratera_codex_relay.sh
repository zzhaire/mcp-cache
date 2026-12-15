#!/bin/sh
# Codex against Paratera through a local relay that removes Codex's own
# request_user_input tool (the C3 group, second form). Point `codex_cli` here.
here=$(cd "$(dirname "$0")/.." && pwd)
exec "$here/.venv/bin/python" "$here/scripts/paratera_codex_relay.py" "$@"
