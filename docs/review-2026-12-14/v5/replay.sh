#!/bin/sh
# Run in experiments. A new output directory keeps archived results intact.
set -eu
d=docs/review-2026-12-14/v5
out=${1:-$(mktemp -d)}
mkdir -p "$out/runs"
echo "Replaying into $out"
export d out
export REPLAY_OUTPUT="$out"
for p in checks transfer extra mixed; do
    for arm in previous receipts demand one_step; do echo "$p $arm"; done
done | xargs -P4 -n2 sh -c '
 if [ "$2" = "one_step" ]; then
     .venv/bin/python "$d/unsafe.py" "$1" "$out/runs"
 else
     .venv/bin/python "$d/study.py" "$1" "$2" "$out/runs"
 fi' _
printf '%s\n' 94400 94408 94416 94424 stress | xargs -P4 -n1 .venv/bin/python "$d/stress.py" "$out/stress"
.venv/bin/python "$d/stress.py" "$out/stress" export
.venv/bin/python "$d/compare_plans.py"
.venv/bin/python "$d/results.py" "$out/runs"
