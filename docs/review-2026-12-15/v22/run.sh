#!/bin/sh
# Run from experiments using the existing local Lab and domain dependencies.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
h=$p/v22
out=$(mktemp -d)
echo "$out"
export PYTHONPATH="$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$h/test22.py"
{
    for mode in ordered compact paced bound confirm guarded minimal selected retained dual; do
        for part in checks extra transfer play; do echo "$mode $part"; done
        if [ "$mode" != compact ]; then
            for part in edges collections twins mixed; do echo "$mode $part"; done
        fi
    done
    for mode in late dispatch; do echo "$mode transfer"; echo "$mode play"; done
    for mode in ordered bound guarded minimal selected retained dual; do echo "$mode shock";done
    for mode in ordered bound confirm retained dual; do echo "$mode end";done
    for mode in retained bound dual; do echo "$mode pair"; done
} | xargs -n2 -P 4 sh -c '
    run_case(){
        case "$3" in
        play) .venv/bin/python "$0/play22.py" "$2" "$1";;
        end) .venv/bin/python "$0/play22.py" "$2" "$1/boundary" end;;
        pair) .venv/bin/python "$0/play22.py" "$2" "$1/pair" pair;;
        shock) .venv/bin/python "$0/shock22.py" "$2" "$1";;
        *) .venv/bin/python "$0/runner22.py" "$2" "$3" "$1";;
        esac
    }
    run_case "$1" "$2" "$3" >"$1/$2-$3.log" 2>&1 || { tail -16 "$1/$2-$3.log"; exit 1; }
' "$h" "$out"
.venv/bin/python "$h/report22.py" "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$h/frontier22.py" "$out"
