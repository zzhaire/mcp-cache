#!/bin/sh
# Codex against Paratera's OpenAI-compatible Responses endpoint (the C3 group:
# Codex + DeepSeek-V4.1-Flash). Point `codex_cli` at this file.
#
# exp_core/model.py runs `codex exec --ignore-user-config ...`, so a provider in
# ~/.codex/config.toml is never read; the provider has to arrive as -c flags,
# which still apply under --ignore-user-config. They go right after `exec`.
# The key lives in configs/paratera.env (git-ignored). Lives in scripts/, so
# code_sha256 is unchanged, like scripts/deepseek_cli.py.
here=$(cd "$(dirname "$0")/.." && pwd)
. "$here/configs/paratera.env"
export PARATERA_API_KEY
bin="${PARATERA_CODEX_BIN:-$HOME/.local/bin/codex}"
if [ "$1" = exec ]; then
  shift
  exec "$bin" exec \
    -c 'model_provider="paratera"' \
    -c 'model_providers.paratera.name="paratera"' \
    -c "model_providers.paratera.base_url=\"$PARATERA_BASE_URL/v1\"" \
    -c 'model_providers.paratera.env_key="PARATERA_API_KEY"' \
    -c 'model_providers.paratera.wire_api="responses"' \
    "$@"
fi
exec "$bin" "$@"
