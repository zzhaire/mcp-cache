#!/bin/sh
# Run from the experiments root. No model API or active subscription required.
set -eu
p=docs/review-2026-12-15/v19
d=docs/review-2026-12-14
out=$(mktemp -d)
export PYTHONPATH="$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$p/test_proven.py"
# Default to the final adapter and matched baseline, with all other research arms opt-in.
mkdir -p "$out/done"
printf '%s\n' transfer checks extra mixed edges risk 0 1 2 3 4 | xargs -P 4 -n1 sh -c '
.venv/bin/python "$0/final19.py" "$2" "$1/done" > "$1/final-$2.log" 2>&1 || { tail -n 12 "$1/final-$2.log";exit 1; }
' "$p" "$out"
printf '%s\n' 0 1 2 3 4 | xargs -P 4 -n1 sh -c '
.venv/bin/python "$0/server_stress.py" "$1" "$2" --strict > "$1/strict-$2.log" 2>&1 || { tail -n 12 "$1/strict-$2.log";exit 1; }
' "$p" "$out"
.venv/bin/python "$p/preserve.py" v16 "$out"
.venv/bin/python "$p/collection_edges.py" baseline "$out"
.venv/bin/python "$p/collection_edges.py" final "$out"
if [ "${1:-}" = "--all" ]; then
  {
    for part in checks extra transfer;do echo "meter19 $part";echo "routes19 $part";done
    for part in checks extra;do echo "witness19 $part";done
    for part in checks extra transfer mixed;do echo "test19 $part";done
    for part in preserve once checks extra transfer mixed;do echo "preserve $part";done
    for part in control new;do echo "routes19 $part";done
    echo 'pressure19 risk'
  } | xargs -P 4 -n2 sh -c '
  .venv/bin/python "$0/$2.py" "$3" "$1" >"$1/$2-$3.log" 2>&1 || { tail -n 12 "$1/$2-$3.log";exit 1; }
  ' "$p" "$out"
  {
    for part in 0 1 2 3 4;do echo "server_stress $part";done
    for part in recorded stop fill;do echo "stop19 $part";done
  } | xargs -P 4 -n2 sh -c '
  .venv/bin/python "$0/$2.py" "$1" "$3" >"$1/$2-$3.log" 2>&1 || { tail -n 12 "$1/$2-$3.log";exit 1; }
  ' "$p" "$out"
  .venv/bin/python "$p/verify.py" "$out"
else
  for file in scripted pressure mcp-pressure replay wire witness;do cp "$p/$file.csv" "$out/";done
fi
.venv/bin/python "$p/audit_final.py" "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
