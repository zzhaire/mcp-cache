#!/bin/sh
# Run from the experiments root on an isolated temporary result path.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
c=$p/v26
export PYTHONPATH="$PWD/$c:$PWD/$p/v25:$PWD/$p/v24:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$c/test26.py"
{
    for mode in base settle inline;do
        for part in transfer checks extra reports rotate mixed cross shock edges twins collections quote order revoke;do
            echo "$mode $part"
        done
    done
    for mode in vertical anchor combined join guard closed;do echo "$mode transfer"; done
    printf '%s\n' 'closed quote' 'closed order' 'anchor quote'
} >"$out/jobs.txt"
sh "$c/jobs.sh" "$c" "$out" <"$out/jobs.txt"
for g in fixed rotate trial;do .venv/bin/python "$c/sim26.py" "$out" 50 "$g"; done
.venv/bin/python "$c/ordering26.py" "$out" closed settle
for g in pulse26 ledger26 limits26 missing26;do .venv/bin/python "$c/$g.py" "$out"; done
.venv/bin/python "$c/report26.py" "$out" "$out/report"
shasum -a 256 -c "$d/v4/server-before.sha256"
