#!/bin/sh
# Run from the experiments root on an isolated temporary result path.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
r=$p/comparison
e=$p/v27
export PYTHONPATH="$PWD/$e:$PWD/$p/v26:$PWD/$p/v25:$PWD/$p/v24:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
{
for mode in adjacent diverse isolate strict survey pilot; do
for part in quote revoke order triad payment profile;do echo "$mode $part";done
done
for mode in settle inline;do for part in triad payment profile;do echo "$mode $part";done;done
} | xargs -P4 -n2 sh -c '
    set -eu
    tmp="$1/work/$2-$3"
    mkdir -p "$tmp"
    .venv/bin/python "$0/fill.py" "$2" "$3" "$tmp" > "$1/$2-$3.log" 2>&1 || { tail -12 "$1/$2-$3.log"; exit 1; }
    cp "$tmp/$2-$3.csv" "$1/"
' "$r" "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
