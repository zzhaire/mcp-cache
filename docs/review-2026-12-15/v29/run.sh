#!/bin/sh
# Run from the experiments root on an isolated temporary result path.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
f=$p/v29
export PYTHONPATH="$PWD/$f:$PWD/$p/v27:$PWD/$p/v26:$PWD/$p/v25:$PWD/$p/v24:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
parts="checks extra transfer edges collections twins mixed shock cross reports rotate quote order revoke triad payment profile"
for mode in base narrow target_single guarded_single;do
    for part in $parts;do echo "$mode $part";done
done | sh "$f/jobs.sh" "$f" "$out"
for mode in base target_single guarded_single;do
    .venv/bin/python "$f/audit29.py" "$mode" "$out/$mode-directory"
done
mkdir -p "$out/rw"
for part in checks extra transfer;do
    for m in rw_gateway rw_merchant rw_openai rw_fastmcp strong rw_mehan;do echo "$m $part";done
done | sh "$f/rw.sh" "$f" "$out/rw"
.venv/bin/python "$f/report29.py" "$out" "$out/report"
.venv/bin/python "$f/attribution29.py" "$out" "$out/report"
shasum -a 256 -c "$d/v4/server-before.sha256"
echo "Results in $out/report"
