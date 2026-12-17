#!/bin/sh
set -eu
u=docs/review-2026-12-14/v16
out=$(mktemp -d)
export u out
export PYTHONPATH="$PWD:$PWD/$u/../v15:$PWD/$u/../v14:$PWD/$u/../v12:$PWD/$u/../v11"
echo "$out"
shasum -a 256 -c "$u/../v4/server-before.sha256"
.venv/bin/python "$u/test_deadline.py"
{
 for arm in base strict rank; do
   for part in transfer checks extra mixed; do echo "trial16 $part $arm"; done
   echo "spot16 $arm"
 done
 echo 'trial16 transfer window'
} | xargs -P 4 -L 1 sh -c 'prog=$1;shift;.venv/bin/python "$u/$prog.py" "$@" "$out" >"$out/$prog-$1-${2:-}.log" 2>&1 || { tail -n10 "$out/$prog-$1-${2:-}.log";exit 1; }' _
printf '%s\n' quiet deposits expiry mid_revoke silent mixed bank_deposit bank_revoke bank_mixed owners short_mixed short_bank_mixed short_owners | xargs -P 3 -n1 sh -c '.venv/bin/python "$u/stress16.py" "$1" "$out"' _
.venv/bin/python "$u/songstress.py" "$out"
.venv/bin/python "$u/verify.py" "$out"
shasum -a 256 -c "$u/../v4/server-before.sha256"
