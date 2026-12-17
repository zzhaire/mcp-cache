"""Measure client receipts on 20 development tasks. Scripted decisions only."""

from collections import Counter
from pathlib import Path
import csv, sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v5"))
from study import check, config

SUITE = "lab-team-dev"
BAL = "bank_get_balance"
LIST = "bank_list_accounts"


def tasks():
    return {name: t for suite, name, t in check.cases("extra") if suite == SUITE}


def write(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def run(shard, out):
    mcp = check.comp.runner.MCP
    orig = mcp.tool
    baseline = {
        r["case"]: r
        for r in read(HERE.parent / "v7/scripted.csv")
        if r["suite"] == SUITE and r["arm"] == "fresh"
    }
    rows = []
    for k, t in list(tasks().items())[shard::4]:
        hits = Counter()

        def count(self, name, arguments, control=False):
            if not control:
                key = arguments["name"] if name == "invoke" else name
                hits[key] += 1
            return orig(self, name, arguments, control)

        with (
            patch.object(check.comp, "scripted_agent", check.agent),
            patch.object(mcp, "tool", check.guarded_call(count)),
        ):
            r = check.comp.measure("receipts", SUITE, k, t, config("receipts"))
        assert r["passed"] and not any(
            r[x]
            for x in (
                "notifications",
                "header_checks",
                "after_revocation",
                "stale_values",
                "audit_check_failed",
            )
        )
        assert r["requests"] == sum(hits.values()) == int(baseline[k]["requests"])
        assert r["code_sha256"] == baseline[k]["code_sha256"]
        assert hits[BAL] == int(baseline[k]["bank_rpc"])
        for tool, n in sorted(hits.items()):
            rows.append(dict(task=k, tool=tool, requests=n))
    write(out / f"part-{shard}.csv", rows)


if __name__ == "__main__":
    run(int(sys.argv[1]), Path(sys.argv[2]))
