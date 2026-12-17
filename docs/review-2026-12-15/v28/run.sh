#!/bin/sh
# Run from the experiments root on an isolated temporary result path.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
f=$p/v28
export PYTHONPATH="$PWD/$f:$PWD/$p/v27:$PWD/$p/v26:$PWD/$p/v25:$PWD/$p/v24:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$f/test28.py"
.venv/bin/python "$f/transport28.py" "$out"
.venv/bin/python "$f/public28.py" "$out"
mkdir -p "$out/proof2" "$out/strict"
for part in checks extra transfer; do
    .venv/bin/python "$f/proof28.py" "$part" "$out/proof2"
done
parts='checks extra transfer cross mixed triad reports rotate edges twins collections shock quote order revoke payment profile overlap'
for mode in base decision turn stationary segment; do
    for part in $parts;do echo "$mode $part";done
done | sh "$f/jobs.sh" "$f" "$out"
for part in $parts;do echo "flight $part";done | sh "$f/jobs.sh" "$f" "$out/strict"
.venv/bin/python "$f/cover28.py" "$out"
.venv/bin/python "$f/report28.py" "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
