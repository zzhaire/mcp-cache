#!/bin/sh
set -eu
u=docs/review-2026-12-14/v14
out=$(mktemp -d)
echo "$out"
export u out
export PYTHONPATH="$PWD:$PWD/$u/../v11:$PWD/$u/../v12"
shasum -a 256 -c "$u/../v4/server-before.sha256"
.venv/bin/python "$u/test_host.py"
for arm in base single batch;do
  for p in extra checks transfer mixed;do echo "trial $p $arm";done
  echo "spot $arm"
done | xargs -P 5 -L 1 sh -c 'prog=$1;shift;.venv/bin/python "$u/$prog.py" "$@" "$out" >"$out/$prog-$1-${2:-}.log" 2>&1 || { tail -n12 "$out/$prog-$1-${2:-}.log";exit 1; }' _
printf '%s\n' quiet deposits expiry mid_revoke silent mixed bank_deposit bank_revoke bank_mixed|xargs -P 3 -n1 sh -c '.venv/bin/python "$u/stress14.py" "$1" "$out"' _
.venv/bin/python "$u/verify.py" "$out"
shasum -a 256 -c "$u/../v4/server-before.sha256"
