#!/bin/sh
# From experiments. Local scripted tasks and synthetic diagnostics only.
set -eu
d=docs/review-2026-12-14/v10
out=$(mktemp -d)
export d out
echo "Local results in $out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
printf '%s\n' live wave full directory|xargs -n1 -P 4 sh -c '.venv/bin/python "$d/report.py" "$1" "$out"' _
printf '%s\n' quiet rare frequent between after_list last_revoke last_credit|xargs -n1 -P 3 sh -c '.venv/bin/python "$d/report_stress.py" "$1" "$out"' _
printf '%s\n' live wave full directory|xargs -n1 -P 4 sh -c '.venv/bin/python "$d/check_mcp.py" "$1" "$out"' _
printf '%s\n' live full directory | xargs -n1 -P 3 sh -c '.venv/bin/python "$d/team_fault.py" "$1" "$out"' _
.venv/bin/python "$d/summarize_reports.py" "$out"
shasum -a 256 -c "$d/../v4/server-before.sha256"
