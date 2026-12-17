#!/bin/sh
# No model calls. Run from experiments/
set -eu
d=docs/review-2026-12-14/v13
out=$(mktemp -d)
echo "$out"
export d out
export PYTHONPATH="$PWD:$PWD/$d/../v12:$PWD/$d/../v11"
shasum -a 256 -c "$d/../v4/server-before.sha256"
for arm in base bind exact;do
  for p in transfer extra checks mixed;do echo "run $p $arm";done
  echo "spot $arm"
  echo "trigger $arm"
done | xargs -P 4 -L 1 sh -c 'prog=$1;shift;.venv/bin/python "$d/$prog.py" "$@" "$out" >"$out/$prog-$1-${2:-}.log" 2>&1 || { tail -n10 "$out/$prog-$1-${2:-}.log";exit 1; }' _
printf '%s\n' quiet deposits expiry mid_revoke silent mixed | xargs -n1 -P 3 sh -c '.venv/bin/python "$d/stress.py" "$1" "$out"' _
.venv/bin/python "$d/test_codec.py"
.venv/bin/python "$d/verify.py" "$out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
