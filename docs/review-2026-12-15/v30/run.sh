#!/bin/sh
# Run from the experiments root on an isolated temporary result path.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
f=$p/v29
v=$p/v30
export PYTHONPATH="$PWD/$v:$PWD/$f:$PWD/$p/v27:$PWD/$p/v26:$PWD/$p/v25:$PWD/$p/v24:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
for mode in fastmcp calls catalog aligned live temporal guarded;do
    for part in checks extra transfer;do echo "$mode $part";done
done | sh "$v/jobs.sh" "$v" "$out"
.venv/bin/python "$v/report30.py" "$out" "$out/report"
shasum -a 256 -c "$d/v4/server-before.sha256"
echo "Results in $out/report"
