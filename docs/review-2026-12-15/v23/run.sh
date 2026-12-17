#!/bin/sh
# From experiments. Existing original Lab dependencies only.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
g=$p/v23
out=$(mktemp -d)
echo "$out"
export PYTHONPATH="$PWD/$g:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$g/test23.py"
for mode in intent joint head; do
    for part in play twins edges shock collections mixed checks extra transfer; do
        echo "$mode $part"
    done
done | sh "$g/jobs.sh" "$g" "$out"
printf '%s\n' intent joint head bound dual | xargs -P 4 -n1 sh -c '
    .venv/bin/python "$0/probe23.py" "$2" "$1/pairs" >"$1/$2-pair.log" 2>&1 || { tail -15 "$1/$2-pair.log"; exit 1; }
' "$g" "$out"
.venv/bin/python "$g/stress23.py" "$out" 100
.venv/bin/python "$g/causal23.py" "$out"
for part in checks extra transfer;do
    .venv/bin/python "$g/cover23.py" "$part" "$out"
done
.venv/bin/python "$g/check23.py" "$out"
.venv/bin/python "$g/budget23.py" "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
