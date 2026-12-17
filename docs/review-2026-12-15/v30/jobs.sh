#!/bin/sh
set -eu
xargs -P4 -n2 sh -c '
    set -eu
    tmp="$1/$2-$3"
    mkdir -p "$tmp"
    .venv/bin/python "$0/audit30.py" "$2" "$3" "$tmp" > "$tmp/log" 2>&1 || { tail -10 "$tmp/log"; exit 1; }
' "$1" "$2"
