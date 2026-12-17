"""Run only previously missing stress groups with their original planner, in isolation."""

from pathlib import Path
import sys
import run25, run26
import challenge26, ordering26, revoke26, switch27, payment27, profile27

suites = dict(
    quote=challenge26,
    order=ordering26,
    revoke=revoke26,
    triad=switch27,
    payment=payment27,
    profile=profile27,
)
if __name__ == "__main__":
    mode, part, folder = sys.argv[1:]
    ctx = run26.planner(mode) if mode in ("settle", "inline") else run25.planner()
    with ctx:
        suites[part].run(mode, Path(folder))
