#!/bin/sh
# Rebuild the team comparison and its page from every finished real run.
cd "$(dirname "$0")/.."
B=results/team-base-haiku,results/team-base-haiku-rep1
.venv/bin/python scripts/team_report.py "bare=${B}:bare" "strong=${B}:strong" "unified=${B}:ours" \
  final=results/team-shadow-haiku,results/team-shadow-haiku-rep1:ours \
  pause=results/team-pause1-haiku,results/team-pause1-haiku-rep1:ours \
  nopause=results/team-tuned-haiku,results/team-tuned-haiku-rep1:ours \
  --vs strong,bare,pause --json results/team-report.json
.venv/bin/python scripts/team_page.py results/team-report.json docs/team-report.html
