#!/bin/sh
set -eu
d=docs/review-2026-12-14/v12
out=$(mktemp -d)
export d out
echo "$out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
{ for mode in base both; do for part in transfer extra checks mixed;do echo "$part $mode";done;done
for mode in album pages; do echo "transfer $mode pilot";done; } | xargs -P 5 -L 1 sh -c '.venv/bin/python "$d/replay.py" "$1" "$2" "$out" ${3:+"$3"} > "$out/$1-$2.log" 2>&1 || { tail -n12 "$out/$1-$2.log";exit 1; }' _
.venv/bin/python "$d/stress.py" "$out"
for mode in base both;do .venv/bin/python "$d/expiry.py" "$mode" "$out";done
.venv/bin/python "$d/test_bulk.py"
.venv/bin/python "$d/verify.py" "$out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
