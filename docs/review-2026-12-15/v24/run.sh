#!/bin/sh
# Run from experiments. Uses the existing environment and local MCP processes only.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
b=$p/v24
export PYTHONPATH="$PWD/$b:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$b/pressure24.py" "$out" 100
.venv/bin/python "$b/need24.py" "$out"
for mode in control broad strict repeat products flight branch; do
    for part in checks extra transfer cross; do echo "$mode $part"; done
    case "$mode" in control|branch|broad) echo "$mode edges"; echo "$mode shock";; esac
    case "$mode" in control|branch) echo "$mode mixed";; esac
done | sh "$b/jobs.sh" "$b" "$out"
.venv/bin/python "$b/check24.py" "$out" "$out/report"
shasum -a 256 -c "$d/v4/server-before.sha256"
