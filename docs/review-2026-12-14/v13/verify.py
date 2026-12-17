"""Verify paired, local metrics; no generation, no web access."""

import sys, csv, statistics
from pathlib import Path

root = Path(__file__).resolve().parent
out = Path(sys.argv[1]) if len(sys.argv) > 1 else root


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def write(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


variants = ("base", "bind", "exact")
modes = "quiet deposits expiry mid_revoke silent mixed".split()
parts = "checks extra transfer mixed spot trigger".split()
if out != root:
    rows = []
    for m in variants:
        for p in parts:
            for r in read(out / f"{p}-{m}.csv"):
                r.pop("model_steps", None)
                r.setdefault("refs", "0")
                r.setdefault("display_rows", "0")
                rows.append(dict(part=p, **r))
    write(out / "scripted.csv", rows)
    write(out / "stress.csv", [r for m in modes for r in read(out / f"risk-{m}.csv")])
rows = read(out / "scripted.csv")
risks = read(out / "stress.csv")
assert len(rows) == 3 * 112 and len(risks) == 1800
ref = {
    (r["suite"], r["case"]): r
    for r in read(root.parent / "v12/scripted.csv")
    if r["mode"] == "both" and r["suite"] != "expiry"
}
assert len(ref) == 105
idx = {(r["suite"], r["case"], r["arm13"]): r for r in rows}
assert len(idx) == len(rows)
stats = "requests passed logical m1_hits m2_hits m3_hits m4_hits published frames balance_rpc prefetch stale_values after_revocation audited_deliveries".split()
for r in rows:
    k = r["suite"], r["case"]
    base = idx[*k, "base"]
    assert r["audit_measured"] == "True" and not any(
        int(r[f])
        for f in (
            "stale_values",
            "after_revocation",
            "audit_check_failed",
            "notifications",
            "header_checks",
        )
    )
    assert (
        r["policy_sha256"] == base["policy_sha256"]
        and r["code_sha256"] == base["code_sha256"]
    )
    if r["arm13"] == "exact":
        for f in stats + ["logical_sha"]:
            assert r[f] == base[f], (k, f, r[f], base[f])
    if r["part"] not in ("spot", "trigger"):
        for f in "passed requests balance_rpc".split():
            assert r[f] == ref[k][f], (k, f)
        if r["arm13"] == "base":
            for f in "m2_hits published prefetch".split():
                assert r[f] == ref[k][f]
    if r["part"] == "trigger":
        assert int(r["passed"]) == int(r["arm13"] != "bind")
    if r["part"] == "spot":
        assert int(r["passed"])
    assert int(r["logical"]) + int(r["bound"]) == int(base["logical"]), (k, r["arm13"])
risk = {(r["mode"], int(r["seed"]), r["arm13"]): r for r in risks}
for m in modes:
    for seed in range(38100, 38200):
        for arm in variants:
            r = risk[m, seed, arm]
            assert (
                r["passed"] == "1" and r["stale_values"] == r["after_revocation"] == "0"
            )
            assert r["requests"] == risk[m, seed, "base"]["requests"]
            assert int(r["logical"]) + int(r["bound"]) == int(
                risk[m, seed, "base"]["logical"]
            )
            if arm == "exact":
                assert int(r["checked"]) >= 12
            if seed == 38100:
                for f in "passed requests logical bound m2_hits".split():
                    assert r[f] == idx[m, f"static-{m}-{seed}", arm][f]
results = []


def group(title, items):
    for arm in variants:
        these = [r for r in items if r["arm13"] == arm]

        def total(k):
            return sum(int(r.get(k, 0)) for r in these)

        r = dict(
            group=title,
            arm=arm,
            n=len(these),
            **{
                k: total(k)
                for k in stats
                + "bound full mixed tokens packed_tokens tools_tokens packed_tools_tokens changed_frames refs display_rows".split()
            },
        )
        r.update(
            reused_tasks=sum(int(t["bound"]) > 0 for t in these),
            packed_tasks=sum(int(t["changed_frames"]) > 0 for t in these),
        )
        for key in ("tokens", "tools_tokens"):
            r[key + "_reduction_pct"] = round(
                100 * (1 - r["packed_" + key] / r[key]), 2
            )
        results.append(r)


dev = [
    r
    for r in rows
    if r["part"] not in ("trigger", "spot", "mixed") and r["suite"] != "probe"
]
assert len(dev) == 270
group("development", dev)
for s in sorted(set(r["suite"] for r in dev)):
    group(s, [r for r in dev if r["suite"] == s])
for p in ("trigger", "spot", "mixed", "probe"):
    group(p, [r for r in rows if r["part"] == p or (p == "probe" and r["suite"] == p)])
write(out / "summary.csv", results)
summary = []
for m in ["total"] + modes:
    for a in variants:
        g = [r for r in risks if r["arm13"] == a and (m == "total" or r["mode"] == m)]
        summary.append(
            dict(
                mode=m,
                arm=a,
                n=len(g),
                **{
                    k: sum(int(r[k]) for r in g)
                    for k in "passed requests logical m2_hits bound checked stale_values after_revocation".split()
                },
            )
        )
write(out / "stress-summary.csv", summary)
print("Verified", len(rows), "MCP trials and", len(risks), "fault replays")

exact = [r for r in dev if r["arm13"] == "exact"]
gain = lambda r: int(r["tokens"]) - int(r["packed_tokens"])
largest = max(exact, key=gain)
others = [r for r in exact if r != largest]
print(
    "Median pct",
    round(statistics.median(100 * gain(r) / int(r["tokens"]) for r in exact), 2),
    "Largest",
    largest["case"],
    "share",
    round(100 * gain(largest) / sum(map(gain, exact)), 2),
    "Other pct",
    round(100 * sum(map(gain, others)) / sum(int(r["tokens"]) for r in others), 2),
)
