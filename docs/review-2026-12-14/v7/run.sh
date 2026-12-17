#!/bin/sh
# Run from the experiments root. Results stay outside the archived tables.
set -eu
d=docs/review-2026-12-14/v7
out=$(mktemp -d "${TMPDIR:-/tmp}/seq-balance.XXXXXXXX")
export d out
echo "Output directory $out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
arms='fresh ttl1 ttl4 first two stable one tail half'
for part in checks mixed extra transfer; do
    for a in $arms; do printf '%s %s\n' "$part" "$a"; done
done | xargs -P 5 -n 2 sh -c '.venv/bin/python "$d/replay.py" "$1" "$2" "$out" >"$out/$1-$2.log" 2>&1' _
printf '%s\n' quiet rare frequent blind revoke burst last_credit last_revoke random_credit random_revoke |
    xargs -P 3 -n 1 sh -c '.venv/bin/python "$d/sequential_stress.py" "$1" "$out"' _
printf '%s\n' $arms | xargs -P 3 -n 1 sh -c '.venv/bin/python "$d/spot.py" "$out" "$1"' _
.venv/bin/python "$d/combined.py" "$out"
.venv/bin/python "$d/report.py" "$out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
cat "$out/comparison.csv"
