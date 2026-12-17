"""Recalculate paired figures and verify Host autonomy does not change the tool trace."""

import sys, csv
from pathlib import Path

root = Path(__file__).resolve().parent
out = Path(sys.argv[1]) if len(sys.argv) > 1 else root


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def write(p, items):
    with p.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(items[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(items)


arms = ("base", "single", "batch")
modes = "quiet deposits expiry mid_revoke silent mixed bank_deposit bank_revoke bank_mixed".split()
if out != root:
    write(
        out / "scripted.csv",
        [
            dict(part=p, **r)
            for arm in arms
            for p in ("checks", "extra", "transfer", "mixed", "spot")
            for r in read(out / f"{p}-{arm}.csv")
        ],
    )
    write(out / "stress.csv", [r for m in modes for r in read(out / f"risk-{m}.csv")])
main = read(out / "scripted.csv")
risk = read(out / "stress.csv")
assert len(main) == 345 and len(risk) == 2700
idx = {(r["suite"], r["case"], r["host_plan"]): r for r in main}
old = {
    (r["suite"], r["case"]): r
    for r in read(root.parent / "v13/scripted.csv")
    if r["arm13"] == "base" and r["part"] not in ("trigger", "spot")
}
assert len(idx) == 345 and len(old) == 105
for row in main:
    k = row["suite"], row["case"]
    ref = idx[*k, "base"]
    assert row["audit_measured"] == "True" and all(
        int(row[f]) == 0
        for f in "audit_check_failed stale_values after_revocation drift notifications header_checks".split()
    )
    for (
        f
    ) in "passed requests logical trajectory frames balance_rpc shop_list shop_detail published prefetch m1_hits m2_hits m3_hits m4_hits audited_deliveries code_sha256 policy_sha256".split():
        assert row[f] == ref[f], (k, f)
        if row["part"] != "spot" and f != "trajectory":
            assert row[f] == old[k][f], (k, f, row[f], old[k][f])
    assert int(row["auto"]) == sum(
        int(row[f]) for f in ("point", "directory", "detail")
    )
    if row["host_plan"] == "single":
        assert row["auto"] == row["reads"]
    if row["part"] == "spot":
        assert row["passed"] == "1"
by = {(r["scenario"], int(r["seed"]), r["host_plan"]): r for r in risk}
assert len(by) == 2700
for m in modes:
    for seed in range(38100, 38200):
        for arm in arms:
            r = by[m, seed, arm]
            assert (
                r["passed"] == "1" and r["stale_values"] == r["after_revocation"] == "0"
            )
            for f in "requests logical frames m2_hits".split():
                assert r[f] == by[m, seed, "base"][f]
            if seed == 38100:
                spot = next(
                    s
                    for s in main
                    if s["part"] == "spot" and s["suite"] == m and s["host_plan"] == arm
                )
                for f in "requests logical frames m2_hits auto reads".split():
                    assert r[f] == spot[f], (m, arm, f, r[f], spot[f])


def summarize(scope, source, full=True):
    for arm in arms:
        rows = [r for r in source if r["host_plan"] == arm]

        def total(key):
            return sum(int(r[key]) for r in rows)

        auto = total("auto")
        frames = total("frames")
        summary = dict(
            scope=scope,
            arm=arm,
            n=len(rows),
            covered=sum(int(r["auto"]) > 0 for r in rows),
            passed=total("passed"),
            requests=total("requests"),
            logical=total("logical"),
            frames=frames,
            auto=auto,
            remaining=frames - auto,
            delegated_pct=round(100 * auto / frames, 2),
            reads=total("reads"),
            stale=total("stale_values"),
            revoked=total("after_revocation"),
            m2=total("m2_hits"),
        )
        if full:
            summary.update(
                **{
                    k: total(k)
                    for k in "point directory detail bank_batches balance_rpc published prefetch input bypassed".split()
                },
                input_pct=round(100 * total("bypassed") / total("input"), 2),
            )
        yield summary


dev = [r for r in main if r["part"] not in ("mixed", "spot") and r["suite"] != "probe"]
assert len(dev) == 270
groups = list(summarize("development", dev))
for s in sorted(set(r["suite"] for r in main if r["part"] != "spot")):
    groups.extend(
        summarize(s, [r for r in main if r["part"] != "spot" and r["suite"] == s])
    )
groups.extend(summarize("spot", [r for r in main if r["part"] == "spot"]))
groups.extend(summarize("trigger", [r for r in main if r["suite"] == "trigger"]))
write(out / "summary.csv", groups)
groups = list(summarize("all", risk, False)) + list(
    summarize("bank", [r for r in risk if r["scenario"].startswith("bank")], False)
)
for m in modes:
    groups.extend(summarize(m, [r for r in risk if r["scenario"] == m], False))
write(out / "stress-summary.csv", groups)
print("Verified 345 scripted MCP runs and 2700 fault runs")
