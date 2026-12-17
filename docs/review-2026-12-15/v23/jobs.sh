#!/bin/sh
set -eu
xargs -P 4 -n2 sh -c '
    .venv/bin/python "$0/run23.py" "$2" "$3" "$1" > "$1/$2-$3.log" 2>&1 || { tail -15 "$1/$2-$3.log"; exit 1; }
' "$1" "$2"
