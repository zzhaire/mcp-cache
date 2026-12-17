"""MCP wire-count audit; keep only per-tool counters."""

import sys, json
from pathlib import Path
from collections import Counter
from unittest.mock import patch
from trial import trial, check, write


def meter(part, out):
    MCP = check.comp.runner.MCP
    orig = MCP.tool
    base = check.comp.measure
    rows = []
    totals = Counter()
    seen = set()
    last = None

    def call(self, name, args, control=False):
        nonlocal last
        r = orig(self, name, args, control)
        if name == "lab_advance":
            last = None
        if control:
            return r
        tool = args["name"] if name == "invoke" else name
        item = (tool, json.dumps(args.get("arguments"), sort_keys=True))
        totals[tool, "total"] += 1
        if item in seen:
            totals[tool, "repeat"] += 1
        if item == last:
            totals[tool, "adjacent"] += 1
        if name == "invoke" and not r["ok"]:
            totals[tool, "error"] += 1
        seen.add(item)
        last = item
        return r

    def measure(a, s, k, t, p):
        totals.clear()
        seen.clear()
        r = base(a, s, k, t, p)
        for tool in sorted(set(x[0] for x in totals)):
            rows.append(
                dict(
                    suite=s,
                    case=k,
                    tool=tool,
                    **{
                        f: totals[tool, f]
                        for f in ("total", "repeat", "adjacent", "error")
                    },
                )
            )
        write(out / f"counts-{part}.csv", rows)
        return r

    with patch.object(MCP, "tool", call), patch.object(check.comp, "measure", measure):
        trial(part, "batch", out)


if __name__ == "__main__":
    meter(sys.argv[1], Path(sys.argv[2]))
