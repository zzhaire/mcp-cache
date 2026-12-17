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


parts = ("checks", "extra", "transfer", "mixed", "spot")
arms = ("direct", "owned")
modes = "quiet deposits expiry mid_revoke silent mixed bank_deposit bank_revoke bank_mixed owners".split()


def dev(r):
    return r["suite"] not in ("probe", "mixed") and r.get("part") != "spot"


def key(r):
    return (r["suite"], r["case"])


def same(a, b, keys):
    for k in keys.split():
        assert a[k] == b[k], (k, a[k], b[k], a.get("case", a.get("scenario")))


if out != root:
    write(
        out / "scripted.csv",
        [
            dict(part=p, **r)
            for a in arms
            for p in parts
            for r in read(out / f"{p}-{a}.csv")
        ],
    )
    write(
        out / "wire.csv",
        [r for p in parts[:-1] for r in read(out / f"counts-{p}.csv") if dev(r)],
    )
    write(
        out / "stress.csv",
        [r for m in modes for r in read(out / "risks" / f"risk-{m}.csv")],
    )
old = root.parent / "v14"
base = {key(r): r for r in read(old / "scripted.csv") if r["host_plan"] == "batch"}
main = read(out / "scripted.csv")
wire = read(out / "wire.csv")
assert len(main) == 230 and len(base) == 115
for a in arms:
    assert {key(r) for r in main if r["host_plan"] == a} == set(base)
for r in main:
    same(
        r,
        base[key(r)],
        "part passed requests logical trajectory frames balance_rpc shop_list shop_detail published prefetch m1_hits m2_hits m3_hits m4_hits audited_deliveries code_sha256 policy_sha256",
    )
    assert r["audit_measured"] == "True" and not any(
        int(r[f])
        for f in "audit_check_failed stale_values after_revocation drift notifications header_checks".split()
    )
    assert (r["passed"] == "0") == (r["case"] == "no_second_read")
assert set(map(key, wire)) == {k for k, r in base.items() if dev(r)}
for k in set(map(key, wire)):
    assert sum(int(r["total"]) for r in wire if key(r) == k) == int(base[k]["requests"])


def total(rows, k):
    return sum(int(r.get(k, 0)) for r in rows)


def validate(r):
    assert r["passed"] == "1" and r["stale_values"] == r["after_revocation"] == "0"
    assert sum(int(r[k]) for k in ("auto", "fallback", "rendered")) == int(r["frames"])
    assert int(r["full_turns"]) <= int(r["rendered"])


team = read(out / "independent.csv")
expected = {
    r["case"]: r
    for r in main
    if r["suite"] == "lab-team-dev" and r["host_plan"] == "owned"
}
assert len(team) == len(set(r["case"] for r in team)) == len(expected) == 20
for r in team:
    validate(r)
    same(r, expected[r["case"]], "requests logical frames auto rendered m2_hits")
risk = read(out / "stress.csv")
ref = {
    (r["scenario"], r["seed"]): r
    for r in read(old / "stress.csv")
    if r["host_plan"] == "batch"
}
assert len(risk) == 1000 and {(r["scenario"], int(r["seed"])) for r in risk} == {
    (m, i) for m in modes for i in range(38100, 38200)
}
for r in risk:
    validate(r)
    m, s = r["scenario"], r["seed"]
    same(
        r,
        ref["bank_mixed" if m == "owners" else m, s],
        "requests logical frames m2_hits",
    )
    if s == "38100" and m != "owners":
        spot = next(
            x
            for x in main
            if x["part"] == "spot" and x["suite"] == m and x["host_plan"] == "owned"
        )
        same(r, spot, "requests logical frames auto rendered m2_hits")


def summary(g, a, rows, scripted=True):
    totals = {
        k: total(rows, k)
        for k in "passed requests logical frames auto rendered m2_hits stale_values after_revocation".split()
    }
    count = totals["auto"] + totals["rendered"]
    n = totals["frames"]
    info = dict(
        group=g,
        mode=a,
        n=len(rows),
        covered=sum(int(r["auto"]) + int(r.get("rendered", 0)) > 0 for r in rows),
        **totals,
        host_steps=count,
        remaining=n - count,
        pct=round(100 * count / n, 2),
    )
    if scripted:
        info.update(
            {
                k: total(rows, k)
                for k in "reads balance_rpc published prefetch input bypassed render_tokens".split()
            }
        )
        info["input_pct"] = round(
            100 * (info["bypassed"] + info["render_tokens"]) / info["input"], 2
        )
    else:
        info.update(
            full_turns=total(rows, "full_turns"),
            turns=total(rows, "turns") if g == "team" else 12 * len(rows),
        )
    return info


rows = list(base.values()) + main
groups = {
    "dev": dev,
    **{
        s: lambda r, s=s: dev(r) and r["suite"] == s
        for s in sorted({r["suite"] for r in rows if dev(r)})
    },
    "mixed": lambda r: r["part"] == "mixed",
    "probe": lambda r: r["suite"] == "probe",
    "spot": lambda r: r["part"] == "spot",
}
write(
    out / "summary.csv",
    [
        summary(g, a, [r for r in rows if r["host_plan"] == a and test(r)])
        for g, test in groups.items()
        for a in ("batch", *arms)
    ],
)
write(
    out / "risk-summary.csv",
    [summary("team", "owned", team, False)]
    + [
        summary(g, "owned", [r for r in risk if r["scenario"] in ms], False)
        for g, ms in [("all", modes), ("paired", modes[:-1]), ("bank", modes[6:9])]
        + [(m, [m]) for m in modes]
    ],
)
print(
    "Verified 230 MCP trials, 20 team repeats, 1000 stress runs and paired v14 counts"
)
per_tool = []
for tool in sorted({r["tool"] for r in wire}):
    rs = [r for r in wire if r["tool"] == tool]
    per_tool.append(
        dict(
            tool=tool,
            cases=len(rs),
            **{k: total(rs, k) for k in ("total", "repeat", "error")},
        )
    )
write(out / "wire-summary.csv", sorted(per_tool, key=lambda r: -r["total"]))
