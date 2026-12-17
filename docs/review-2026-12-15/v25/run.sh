#!/bin/sh
# Execute from experiments. Keep every result in a new temporary directory.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
a=$p/v25
export PYTHONPATH="$PWD/$a:$PWD/$p/v24:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
mkdir -p "$out/v16"
.venv/bin/python "$a/test25.py"
shasum -a 256 -c "$d/v4/server-before.sha256"
printf '%s\n' checks extra transfer|xargs -P 3 -n1 sh -c '
.venv/bin/python "$0/trial16.py" "$2" strict "$1/v16" >"$1/v16/$2.log" 2>&1 || { tail -8 "$1/v16/$2.log";exit 1; }
' "$d/v16" "$out"
for mode in pilot survey adjacent diverse isolate strict fenced; do
    for part in checks extra transfer reports rotate mixed cross shock edges twins collections; do
       echo "$mode $part"
    done
done > "$out/jobs.txt"
for mode in route repeat novel hedge; do echo "$mode extra";done >> "$out/jobs.txt"
sh "$a/jobs.sh" "$a" "$out" < "$out/jobs.txt"
for sim in stress25 rotate25;do
    .venv/bin/python "$a/$sim.py" "$out" 50 pilot survey repeat route adjacent novel isolate strict diverse hedge fenced
done
.venv/bin/python "$a/twin25.py" "$out" adjacent novel survey isolate route pilot repeat diverse hedge strict fenced
.venv/bin/python "$a/frontier25.py" "$out"
.venv/bin/python "$a/report25.py" "$out" "$out/report"
shasum -a 256 -c "$d/v4/server-before.sha256"
