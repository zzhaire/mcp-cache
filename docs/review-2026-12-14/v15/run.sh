#!/bin/sh
set -eu
u=docs/review-2026-12-14/v15
out=${1:-$(mktemp -d)}
mkdir -p "$out/risks"
echo "$out"
export u out
export PYTHONPATH="$PWD:$PWD/$u/../v14:$PWD/$u/../v12:$PWD/$u/../v11"
shasum -a 256 -c "$u/../v4/server-before.sha256"
.venv/bin/python "$u/../v14/test_host.py"
.venv/bin/python "$u/test_owned.py"
for p in extra checks transfer mixed;do .venv/bin/python "$u/meter15.py" "$p" "$out"; done
for arm in direct owned;do
  for p in extra checks transfer mixed;do echo "live $p $arm";done
  echo "fault $arm"
done | xargs -P 5 -L 1 sh -c 'prog=$1;shift;.venv/bin/python "$u/$prog.py" "$@" "$out" >"$out/$prog-$1-${2:-}.log" 2>&1 || { tail -n12 "$out/$prog-$1-${2:-}.log";exit 1; }' _
.venv/bin/python "$u/standalone.py" team "$out"
printf '%s\n' quiet deposits expiry mid_revoke silent mixed bank_deposit bank_revoke bank_mixed owners | xargs -P 4 -n1 sh -c '.venv/bin/python "$u/standalone.py" "$1" "$out/risks"' _
.venv/bin/python "$u/verify.py" "$out"
shasum -a 256 -c "$u/../v4/server-before.sha256"
