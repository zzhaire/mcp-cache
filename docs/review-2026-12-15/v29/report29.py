"""Validate experiment sets and ledger reconciliation before publishing results."""

from collections import Counter
from pathlib import Path
import csv, sys
from scan29 import PARTS, CORE

HERE = Path(__file__).resolve().parent
HOST = ["base", "narrow", "target_single", "guarded_single"]
RW = ["rw_openai", "rw_fastmcp", "rw_gateway", "rw_merchant", "rw_mehan", "strong"]


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def key(r):
    return (r["suite"], r["case"])


def gather(root, dest, modes, related):
    orig = {
        key(r): r
        for r in read(HERE.parent / "comparison/baselines.csv")
        if r["arm"] == "original"
    }
    ref = {
        (t["part"], t["case"])
        for t in read(HERE.parent / "v27/cases.csv")
        if t["mode"] == "verified" and t["part"] not in CORE and t["suite"] != "probe"
    }
    assert len(orig) == 90 and len(ref) == 133
    allcases = []
    tools = []
    incidents = []
    summary = []
    issues = []
    for mode in modes:
        groups = {"core": [], "stress": [], "probe": []}
        for part in CORE if related else PARTS:
            directory = root / (mode + "-" + part)
            ledger = read(directory / "tools.csv")
            paid = Counter()
            for t in ledger:
                assert t["mode"] == mode and t["part"] == part
                paid[t["case"]] += int(t["requests"])
            rows = read(directory / "cases.csv")
            assert set(paid) <= set(r["case"] for r in rows)
            for r in rows:
                assert (
                    r["mode"] == mode
                    and r["part"] == part
                    and not int(r["audit_check_failed"])
                )
                r["paid"] = paid[r["case"]]
                assert r["paid"] == int(r["requests"])
                if related:
                    del r[
                        "balances"
                    ]  # wire calls include failures, not successful balances
                block = (
                    "probe"
                    if r["suite"] == "probe"
                    else "core" if part in CORE else "stress"
                )
                groups[block].append(r)
                if mode == "base" and block == "core":
                    assert all(
                        orig[key(r)][c] == r[c]
                        for c in "passed requests prefetch m2_hits published audited_deliveries stale_values after_revocation".split()
                    )
            allcases.extend(rows)
            tools.extend(ledger)
            if not related:
                errors = read(directory / "issues.csv")
                assert len(errors) == sum(
                    int(r["stale_values"]) + int(r["after_revocation"]) for r in rows
                )
                issues.extend(errors)
                if mode == "base" and part in CORE:
                    incidents.extend(
                        t
                        for t in errors
                        if t["case"] in {r["case"] for r in groups["core"]}
                    )
        assert len(groups["core"]) == 90 and {key(t) for t in groups["core"]} == set(
            orig
        )
        if not related:
            assert (
                len(groups["stress"]) == 133
                and {(t["part"], t["case"]) for t in groups["stress"]} == ref
            )
            assert len(groups["probe"]) == 7
        for block, sub in groups.items():
            if not sub:
                continue
            cols = "passed requests m2_hits published prefetch stale_values after_revocation audit_check_failed audited_deliveries balances steps searches answer_hits exhausted".split()
            entry = dict(
                mode=mode,
                block=block,
                n=len(sub),
                **{
                    field: sum(int(r[field]) for r in sub)
                    for field in cols
                    if field in sub[0]
                },
            )
            print(*entry.values())
            summary.append(entry)
    prefix = "rw-" if related else ""
    for name, data in [("cases", allcases), ("tools", tools), ("summary", summary)]:
        write(dest / (prefix + name + ".csv"), data)
    if not related:
        assert Counter((i["where"], i["kind"]) for i in incidents) == {
            ("reference", "stale"): 6,
            ("result", "stale"): 6,
            ("reference", "after_revocation"): 2,
        }
        write(dest / "incidents.csv", incidents)
        write(dest / "issues.csv", issues)
        for name in ("cases", "issues"):
            write(
                dest / ("directory-" + name + ".csv"),
                [
                    r
                    for m in modes
                    if m != "narrow"
                    for r in read(root / (m + "-directory") / (name + ".csv"))
                ],
            )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    dest = Path(sys.argv[2])
    dest.mkdir(exist_ok=True, parents=True)
    if "rw" not in sys.argv[3:]:
        gather(root, dest, HOST, False)
    if "host" not in sys.argv[3:]:
        gather(root / "rw", dest, RW, True)
