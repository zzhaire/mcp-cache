"""Compare declared script demand to explicit parallel reader groups only."""

import csv
from collections import Counter
from parallel import HERE, BAL, check
from risk import write


def load(name):
    with (HERE / name).open() as f:
        return list(csv.DictReader(f))


def verify():
    totals = Counter()
    details = []
    for part in ("checks", "extra", "transfer"):
        for suite, case, t in check.cases(part):
            if suite == "probe":
                continue
            demands = [
                [
                    c["arguments"]["account"]
                    for s in turn["steps"]
                    for c in s
                    if c["name"] == BAL
                ]
                for turn in t["gold"]
            ]
            calls = sum(map(len, demands))
            waves = t.get("parallel", [])
            duplicate = 0
            parallel = 0
            for g in waves:
                assert len({t["agents"][i] for i in g}) == len(g)
                assert all(len(t["gold"][i]["steps"]) == 1 for i in g)
                accounts = [key for i in g for key in demands[i]]
                assert all(len(set(demands[i])) == len(demands[i]) for i in g)
                parallel += len(accounts)
                duplicate += len(accounts) - len(set(accounts))
            row = dict(
                suite=suite,
                task=case,
                reference_calls=calls,
                parallel_calls=parallel,
                joint_savings=duplicate,
            )
            totals.update({k: v for k, v in row.items() if isinstance(v, int)})
            details.append(row)
    write("coverage.csv", details)
    pairs = load("parallel.csv")
    assert len(details) == 90 and len(pairs) == 3
    assert sum(int(x["saved"]) for x in pairs) == totals["joint_savings"]
    assert all(
        x["base_pass"] == x["joint_pass"] == x["same_receipts"] == "1"
        and x["stale"] == x["revoked"] == "0"
        for x in pairs
    )
    rows = load("waves.csv")
    assert len(rows) == len(set((r["arm"], r["seed"]) for r in rows)) == 200
    assert all(int(x["errors"]) == 0 and int(x["deliveries"]) == 400 for x in rows)
    print(totals)
    print(
        "sequential tasks with balance reads",
        sum(r["reference_calls"] > 0 and not r["parallel_calls"] for r in details),
    )
    print(
        "team",
        sum(r["reference_calls"] for r in details if r["suite"] == "lab-team-dev"),
    )
    print("actual overlap", sum(int(x["saved"]) for x in pairs))
    for arm in ("joint", "separate"):
        print(arm, sum(int(r["requests"]) for r in rows if r["arm"] == arm))


if __name__ == "__main__":
    verify()
