#!/bin/sh
# Run from the experiments root on an isolated temporary result path.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
e=$p/v27
export PYTHONPATH="$PWD/$e:$PWD/$p/v26:$PWD/$p/v25:$PWD/$p/v24:$PWD/$p/v23:$PWD/$p/v22:$PWD/$p/v21:$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
out=$(mktemp -d)
echo "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
.venv/bin/python "$e/test27.py"
{
  for m in fast confirm bracket shield plain verified;do
    for p in checks extra transfer edges collections twins shock mixed cross reports rotate quote order revoke triad payment profile;do
      echo "$m $p"
    done
  done
  printf '%s\n' 'fixed extra' 'fixed triad' 'payguard transfer' 'payguard payment' 'intent transfer' 'intent payment'
} >"$out/jobs.txt"
sh "$e/jobs.sh" "$e" "$out" <"$out/jobs.txt"
.venv/bin/python "$e/scan27.py" "$out" fast confirm bracket fixed shield
.venv/bin/python "$e/switch27.py" "$out" 50 fast confirm bracket fixed shield
.venv/bin/python "$e/after27.py" "$out"
.venv/bin/python "$e/report27.py" "$out" "$out/report"
shasum -a 256 -c "$d/v4/server-before.sha256"
