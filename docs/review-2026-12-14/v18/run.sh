#!/bin/sh
set -eu
u=docs/review-2026-12-14/v18
out=$(mktemp -d)
echo "$out"
export PYTHONPATH="$PWD:$PWD/$u/../v16:$PWD/$u/../v15:$PWD/$u/../v14:$PWD/$u/../v12:$PWD/$u/../v11"
shasum -a 256 -c "$u/../v4/server-before.sha256"
.venv/bin/python "$u/pressure.py" "$out"
for part in checks extra transfer; do
    .venv/bin/python "$u/trial.py" "$part" new "$out"
done
for source in lab-real-v3 lab-real-v4-default lab-real-v4-adapted receipts-nOd3PL; do
    .venv/bin/python "$u/trial.py" checks "$source" "$out"
done
.venv/bin/python "$u/verify.py" "$out"
shasum -a 256 -c "$u/../v4/server-before.sha256"
