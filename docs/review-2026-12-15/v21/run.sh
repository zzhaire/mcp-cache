#!/bin/sh
# Run in experiments. Everything is isolated in local processes and a new directory.
set -eu
d=docs/review-2026-12-14
p=docs/review-2026-12-15
y=$p/v21
out=$(mktemp -d)
echo "$out"
export PYTHONPATH="$PWD/$p/v20:$PWD/$p/v19:$PWD:$PWD/$d/v17:$PWD/$d/v16:$PWD/$d/v15:$PWD/$d/v14:$PWD/$d/v12:$PWD/$d/v11"
mkdir -p "$out/cuts"
.venv/bin/python "$y/test21.py"
shasum -a 256 -c "$d/v4/server-before.sha256"
{
  for part in checks extra transfer;do echo "profile $part";done
  for part in checks extra;do echo "cuts $part";done
  for mode in base full direct joint;do
    for part in transfer checks extra edges collections mixed;do echo "$mode $part";done
  done
  for part in checks extra edges collections mixed twins;do echo "linear $part";done
  for mode in auth scan prefix terminal linear rank rapid anchor;do echo "$mode transfer";done
  for mode in base full prefix terminal;do echo "$mode twins";done
  for mode in linear rank rapid anchor joint;do echo "$mode win";done
} | xargs -n2 -P 4 sh -c '
    run_item(){
      case "$3" in
        profile|cuts) .venv/bin/python "$1/${3}21.py" "$4" "$2";;
        *)
          case "$4" in
            win) .venv/bin/python "$1/rankrisk.py" "$3" "$2";;
            twins) .venv/bin/python "$1/twins21.py" "$3" "$2";;
            *) .venv/bin/python "$1/trial21.py" "$3" "$4" "$2";;
          esac;;
      esac
    }
    run_item "$0" "$1" "$2" "$3" >"$1/$2-$3.log" 2>&1 || { tail -16 "$1/$2-$3.log"; exit 1; }
' "$y" "$out"
.venv/bin/python "$y/report21.py" "$out"
shasum -a 256 -c "$d/v4/server-before.sha256"
cat "$out/summary.csv"
