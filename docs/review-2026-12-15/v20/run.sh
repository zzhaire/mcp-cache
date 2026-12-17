#!/bin/sh
# Run from the experiments root. No model, holdout cases or control feedback.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15/v19
j=docs/review-2026-12-15/v20
out=$(mktemp -d)
export PYTHONPATH="$PWD:$PWD/$p:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
mkdir -p "$out/ref" "$out/guard"
.venv/bin/python "$j/batch.py" "$out"
{
    for mode in live directory static private guard;do
        for part in checks extra transfer;do echo "$mode $part";done
        echo "$mode spot"
    done
    for part in checks extra;do echo "certify $part";echo "cold $part";done
    for part in mixed edges collections;do echo "edges $part";done
    echo 'transfer witness'
    echo 'stress 100'
} | xargs -n2 -P 4 sh -c '
    run_job(){
        case "$3" in
            certify|cold) .venv/bin/python "$1/$3.py" "$4" "$2";;
            transfer) .venv/bin/python "$1/transfer.py" "$2";;
            edges) .venv/bin/python "$1/edges.py" "$4" "$2";;
            stress) .venv/bin/python "$1/stress.py" "$2" "$4";;
            *)
            if [ "$4" = spot ];then
                .venv/bin/python "$1/spot20.py" "$3" "$2"
            elif [ "$3" = live ];then
                .venv/bin/python "$1/meter.py" "$4" "$2" .
            else
                .venv/bin/python "$1/meter.py" "$4" "$2" "$3"
            fi;;
        esac
    }
    run_job "$0" "$1" "$2" "$3" >"$1/$2-$3.log" 2>&1 || { tail -16 "$1/$2-$3.log";exit 1; }
' "$j" "$out"
.venv/bin/python "$j/report20.py" "$out"
.venv/bin/python "$j/frontier.py" "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
cat "$out/summary.csv"
