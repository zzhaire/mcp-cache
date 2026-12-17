"""Recount both reference arms with the original v4 driver, without capturing arguments."""

from collections import Counter
import csv
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "review-2026-12-14/v4"))
import check


def run(part, arm, folder):
    comp = check.comp
    original, measure = comp.runner.MCP.tool, comp.measure
    stats = Counter()
    records = []
    assert arm in ("original", "bare")

    def count(self, name, args, control=False):
        result = original(self, name, args, control)
        if not control:
            stats[args["name"] if name == "invoke" else name] += 1
        return result

    def one(arm, suite, case, task, policy):
        stats.clear()
        row = measure(arm, suite, case, task, policy)
        assert sum(stats.values()) == row["requests"], case
        for tool, n in sorted(stats.items()):
            records.append([arm, suite, case, tool, n])
        return row

    def cases(p):
        for t in source(p):
            if t[0] != "probe":
                yield t

    source = check.cases
    with (
        patch.object(comp.runner.MCP, "tool", count),
        patch.object(comp, "measure", one),
        patch.object(check, "cases", cases),
    ):
        check.run(part, arm, folder)
    with (folder / f"{part}-{arm}-tools.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["arm", "suite", "case", "tool", "requests"])
        w.writerows(records)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
