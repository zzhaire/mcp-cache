#!/bin/sh
set -eu
r=docs/review-2026-12-15/comparison
d=docs/review-2026-12-14/v4
out=$(mktemp -d)
echo "$out"
export PYTHONPATH="$PWD"
shasum -a 256 -c "$d/server-before.sha256"
for part in extra transfer checks;do
  for arm in original bare;do echo "$part $arm";done
done | xargs -P4 -n2 sh -c '.venv/bin/python "$0/baselines.py" "$2" "$3" "$1" > "$1/$2-$3.log" 2>&1 || { tail -12 "$1/$2-$3.log"; exit 1; }' "$r" "$out"
shasum -a 256 -c "$d/server-before.sha256"
.venv/bin/python "$r/compare.py" --baselines "$out"
