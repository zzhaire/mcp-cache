#!/bin/sh
# Local development data and scripted model only. No Claude calls.
set -eu
d=docs/review-2026-12-14/v11
out=$(mktemp -d)
export d out
echo "Output directory $out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
for part in checks extra mixed transfer;do for arm in current unpin protected private shared;do echo "$part $arm";done;done|xargs -P 6 -n 2 sh -c '.venv/bin/python "$d/local.py" "$1" "$2" "$out" >"$out/$1-$2.log" 2>&1 || { tail -c 265 "$out/$1-$2.log";exit 1; };echo "$1 $2 ok"' _
printf '%s\n' quiet deposits expiry mid_revoke silent mixed|xargs -n1 -P 3 sh -c '.venv/bin/python "$d/static_stress.py" "$1" "$out"' _
printf '%s\n' current shared private unpin protected|xargs -n1 -P 2 sh -c '.venv/bin/python "$d/spot.py" "$1" "$out" >"$out/spot-$1.log" 2>&1 || { tail -c 400 "$out/spot-$1.log";exit 1; }' _
printf '%s\n' current shared protected|xargs -n1 -P 3 sh -c '.venv/bin/python "$d/expiry.py" "$1" "$out" >"$out/expiry-$1.log" 2>&1 || { tail -c 290 "$out/expiry-$1.log";exit 1; }' _
.venv/bin/python "$d/summarize_local.py" "$out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
