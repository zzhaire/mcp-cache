#!/bin/sh
# Start in experiments/. This script uses local synthetic tasks only.
set -eu
d=docs/review-2026-12-14/v4
out=${1:-$(mktemp -d)}
mkdir -p "$out"
export d out
export CLIENT_TRIAL_OUTPUT="$out"
echo "Results in $out"
for part in checks mixed extra transfer; do
    for arm in precise live original bare no_pin; do
        echo "check.py $part $arm r2"
    done
    for arm in adaptive explicit live; do
        echo "early.py $part $arm r1"
    done
done | xargs -n4 -P4 sh -c '.venv/bin/python "$d/$1" "$2" "$3" "$out/$4"' _
.venv/bin/python "$d/report.py" "$out"
printf '%s\n' 92340 92348 92356 92364 | xargs -P4 -n1 .venv/bin/python "$d/limited.py" "$out/limited"
.venv/bin/python "$d/limited.py" "$out/limited" export
.venv/bin/python "$d/pressure.py"
