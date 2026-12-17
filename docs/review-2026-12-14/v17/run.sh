#!/bin/sh
set -eu
u=docs/review-2026-12-14/v17
out=$(mktemp -d)
export u out
echo "$out"
export PYTHONPATH="$PWD:$PWD/$u/../v16:$PWD/$u/../v15:$PWD/$u/../v14:$PWD/$u/../v12:$PWD/$u/../v11"
shasum -a 256 -c "$u/../v4/server-before.sha256"
{
 for a in base class pair direct;do
   for p in transfer extra checks mixed;do echo "trial17 $p $a";done
 done
 for a in base class pair direct wave single; do echo "spot17 $a"; done
 for p in checks extra; do echo "census17 $p"; done
} | xargs -P 4 -L 1 sh -c 'prog=$1;shift;.venv/bin/python "$u/$prog.py" "$@" "$out" >"$out/$prog-$1-${2:-}.log" 2>&1 || { tail -n12 "$out/$prog-$1-${2:-}.log";exit 1; }' _
printf '%s\n' quiet silent mid_revoke mixed between price stock list_trigger | xargs -P 4 -n1 sh -c '.venv/bin/python "$u/stress17.py" "$1" "$out"' _
.venv/bin/python "$u/twins.py" "$out"
.venv/bin/python "$u/verify.py" "$out"
shasum -a 256 -c "$u/../v4/server-before.sha256"
