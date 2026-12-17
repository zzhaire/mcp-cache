"""Pair by scenario and seed. Negative outcomes must remain visible."""

import csv, sys
from pathlib import Path

root = Path(__file__).resolve().parent
t = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else root
arms = ("base", "class", "pair", "direct")
modes = "quiet silent mixed between price stock mid_revoke list_trigger".split()


def read(f):
    with f.open() as handle:
        return list(csv.DictReader(handle))


def write(f, rs):
    with (t / f).open("w") as handle:
        w = csv.DictWriter(handle, fieldnames=list(rs[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rs)


def same(a, b, keys):
    for k in keys.split():
        assert a[k] == b[k], (a.get("case"), k, a[k], b[k])


def total(rs, k):
    return sum(int(r[k]) for r in rs)


def summarize(label, arm, rs):
    return dict(
        group=label,
        arm=arm,
        n=len(rs),
        **{
            k: total(rs, k)
            for k in "passed requests item stock price stale_values after_revocation".split()
        },
    )


if t != root:
    write(
        "scripted.csv",
        [
            r
            for a in arms
            for part in ("checks", "extra", "transfer", "mixed")
            for r in read(t / f"{part}-{a}.csv")
        ]
        + read(t / "parallel-wave.csv"),
    )
    write("spot.csv", [r for a in (*arms, "wave") for r in read(t / f"spot-{a}.csv")])
    write("pressure.csv", [r for m in modes for r in read(t / f"risk-{m}.csv")])
    write(
        "census.csv",
        [r for p in ("checks", "extra") for r in read(t / f"census-{p}.csv")],
    )
main = read(t / "scripted.csv")
spot = read(t / "spot.csv")
lookup = {(r["case"], r["arm17"]): r for r in main}
old = {
    r["case"]: r
    for r in read(root.parent / "v16/scripted.csv")
    if r["arm16"] == "strict" and r["part"] != "spot"
}
assert len(lookup) == len(main) == 423 and len(old) == 105 and len(spot) == 20
for a in arms:
    assert {r["case"] for r in main if r["arm17"] == a} == set(old)
for r in main + spot:
    assert r["audit_measured"] == "True" and r["requests"] == r["paid"]
    assert all(
        int(r[k]) == 0
        for k in "audit_check_failed drift notifications header_checks".split()
    )
for r in main:
    k = r["case"]
    a = r["arm17"]
    b = lookup[k, "base"]
    if a == "base":
        same(
            r,
            old[k],
            "trajectory requests passed balance_rpc ok_bank_get_balance published prefetch m2_hits code_sha256 policy_sha256",
        )
    if a != "direct":
        same(r, b, "trajectory")
    same(
        r,
        b,
        "passed balance_rpc ok_bank_get_balance auth_login prefetch published code_sha256 policy_sha256 m1_hits m2_hits m3_hits m4_hits",
    )
    assert (
        r["stale_values"]
        == r["after_revocation"]
        == r["mismatch"]
        == r["unchecked"]
        == "0"
    )
    assert (r["passed"] == "0") == (k == "no_second_read")
    assert int(b["requests"]) - int(r["requests"]) == int(r["reused"]) + int(
        b["list_rpc"]
    ) - int(r["list_rpc"])
summary = []
for g in ("dev", "lab-team-dev", "lab-stress", "lab-par", "probe", "mixed"):
    for a in (*arms, "wave") if g == "lab-par" else arms:
        rs = [
            r
            for r in main
            if r["arm17"] == a
            and (
                r["suite"] not in ("probe", "mixed") if g == "dev" else r["suite"] == g
            )
        ]
        bs = [lookup[r["case"], "base"] for r in rs]
        before = total(bs, "requests")
        saved = before - total(rs, "requests")
        row = summarize(g, a, rs)
        row.update(
            saved=saved,
            pct=round(100 * saved / before, 3),
            improved=sum(
                int(r["requests"]) < int(b["requests"]) for r, b in zip(rs, bs)
            ),
            **{
                k: total(rs, k)
                for k in "list_rpc balance_rpc ok_bank_get_balance m2_hits prefetch published".split()
            },
        )
        summary.append(row)
write("summary.csv", summary)
risk = read(t / "pressure.csv")
pair = {(r["mode"], int(r["seed"]), r["arm"]): r for r in risk}
assert len(pair) == len(risk) == 3200
for m in modes:
    for seed in range(47100, 47200):
        b = pair[m, seed, "base"]
        assert b["passed"] == "1" and b["stale_values"] == b["after_revocation"] == "0"
        for a in arms:
            r = pair[m, seed, a]
            assert (
                r["balance"] == b["balance"] and r["mismatch"] == r["unchecked"] == "0"
            )
for r in spot:
    if r["case"].endswith("-47100"):
        q = pair[r["case"][5:-6], 47100, r["arm17"]]
        same(r, q, "passed requests stale_values after_revocation item price stock")
    assert (r["passed"] == "1") == (
        r["arm17"] == "base" or r["case"] == "shop-wave_quiet"
    )
write(
    "pressure-summary.csv",
    [
        summarize(
            m, a, [r for r in risk if r["arm"] == a and (m == "all" or r["mode"] == m)]
        )
        for m in ["all", *modes]
        for a in arms
    ],
)
rows = read(t / "census.csv")
assert len(rows) == 216
for r in rows:
    assert sum(int(r[k]) for k in ["success", "unauthorized", "rate_limited"]) == int(
        r["total"]
    )
    assert r["total"] == lookup[r["case"], "base"][r["tool"].split("_")[-1]]
assert all(
    not int(r[key])
    for r in main
    if r["suite"] == "smoke-v6"
    for key in ("price", "stock", "item")
)
write(
    "census-summary.csv",
    [
        dict(
            tool=n,
            **{
                k: total([r for r in rows if r["tool"] == n], k)
                for k in "total success unauthorized rate_limited repeat same_frame".split()
            },
        )
        for n in sorted({r["tool"] for r in rows})
    ],
)
twins = read(t / "twins.csv")
assert (
    len(twins) == total(twins, "same_history") == total(twins, "different_next") == 500
)
print(
    "Verified 423 original and diagnostic runs, 20 MCP spot checks, 3200 pressure runs and 500 counterfactual pairs."
)
