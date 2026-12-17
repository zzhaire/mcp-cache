#!/bin/sh
set -eu
# Each runner also writes intermediate receipts. Isolate them by part.
xargs -P 4 -n2 sh -c '
    set -eu
    tmp="$1/work/$2-$3"
    mkdir -p "$tmp"
    .venv/bin/python "$0/run28.py" "$2" "$3" "$tmp" > "$1/$2-$3.log" 2>&1 || { tail -15 "$1/$2-$3.log"; exit 1; }
    cp "$tmp/$2-$3.csv" "$1/"
    cp "$tmp/$2-$3-wire.csv" "$1/"
    cp "$tmp/$2-$3-http.csv" "$1/"
' "$1" "$2"
