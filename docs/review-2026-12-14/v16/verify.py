"""Replay paired checks on raw observations. Do not infer savings from Host step counts."""

import csv, sys
from pathlib import Path

here = Path(__file__).resolve().parent
out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else here
modes = ("base", "strict", "rank")
scenarios = "quiet deposits expiry mid_revoke silent mixed bank_deposit bank_revoke bank_mixed owners short_mixed short_bank_mixed short_owners".split()


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def write(name, rows):
    with (out / name).open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def total(rs, k):
    return sum(int(r[k]) for r in rs)


def same(a, b, fields):
    for k in fields.split():
        assert a[k] == b[k], (k, a[k], b[k], a.get("case", a.get("scenario")))


if out != here:
    write(
        "scripted.csv",
        [
            x
            for mode in modes
            for p in ("checks", "extra", "mixed", "transfer", "spot")
            for x in read(out / f"{p}-{mode}.csv")
        ]
        + read(out / "transfer-window.csv"),
    )
    write("pressure.csv", [x for m in scenarios for x in read(out / f"risk-{m}.csv")])
main = read(out / "scripted.csv")
prior = {
    (r["suite"], r["case"]): r
    for r in read(here.parent / "v15/scripted.csv")
    if r["host_plan"] == "owned" and r["part"] != "spot"
}
idx = {(r["arm16"], r["suite"], r["case"]): r for r in main}
assert len(main) == len(idx) == 348 and len(prior) == 105
for arm in modes:
    assert {k[1:] for k in idx if k[0] == arm and k[1] != "spot"} == set(prior)
for r in main:
    mode, s, k = r["arm16"], r["suite"], r["case"]
    b = idx["base", s, k]
    if mode == "base" and s != "spot":
        same(
            r,
            prior[s, k],
            "requests passed policy_sha256 code_sha256 trajectory prefetch published balance_rpc m2_hits logical_sha",
        )
    assert r["audit_measured"] == "True" and r["paid"] == r["requests"]
    assert not any(
        int(r[f])
        for f in "stale_values after_revocation audit_check_failed drift notifications header_checks".split()
    )
    same(
        r,
        b,
        "policy_sha256 code_sha256 prefetch published frames m1_hits m2_hits m3_hits m4_hits auth_login ok_bank_get_balance",
    )
    assert int(b["denied"]) - int(r["denied"]) == int(r["expired"])
    assert int(b["balance_rpc"]) - int(r["balance_rpc"]) == int(
        r["expired_bank_get_balance"]
    )
    delta = sum(
        int(b[f]) - int(r[f]) for f in ("spotify__show_song", "spotify__search_songs")
    )
    assert int(b["requests"]) - int(r["requests"]) == int(r["expired"]) + delta
    if mode == "strict":
        same(r, b, "passed logical_sha trajectory audited_deliveries logical")
    if k != "spot-during":
        same(r, b, "passed logical_sha")
    assert (r["passed"] == "0") == (
        k == "no_second_read" or (k == "spot-during" and mode == "rank")
    )


def dev(r):
    return r["suite"] not in ("probe", "mixed", "spot")


summary = []
for group in (
    "dev",
    "lab-stress",
    "lab-team-dev",
    "smoke-v6",
    "spot",
    "probe",
    "mixed",
):
    for mode in modes + (("window",) if group == "smoke-v6" else ()):
        rs = [
            r
            for r in main
            if r["arm16"] == mode
            and (dev(r) if group == "dev" else r["suite"] == group)
        ]
        sums = {
            k: total(rs, k)
            for k in "passed requests balance_rpc ok_bank_get_balance auth_login denied expired m2_hits published prefetch stale_values after_revocation body_bytes".split()
        }
        base = [idx["base", r["suite"], r["case"]] for r in rs]
        n = total(base, "requests")
        after = sums["requests"] - sums["balance_rpc"]
        summary.append(
            dict(
                group=group,
                arm=mode,
                cases=len(rs),
                **sums,
                non_balance=after,
                saved=n - sums["requests"],
                non_balance_saved=n - total(base, "balance_rpc") - after,
                pct=round(100 * (n - sums["requests"]) / n, 3),
                improved=sum(
                    int(a["requests"]) > int(b["requests"]) for a, b in zip(base, rs)
                ),
            )
        )
write("summary.csv", summary)
stress = read(out / "pressure.csv")
prior_risk = {
    (r["scenario"], r["seed"]): r for r in read(here.parent / "v15/stress.csv")
}
by = {(r["scenario"], int(r["seed"]), int(r["guard"])): r for r in stress}
assert len(stress) == len(by) == 2600
for m in scenarios:
    for seed in range(38100, 38200):
        b, r = by[m, seed, 0], by[m, seed, 1]
        if (m, str(seed)) in prior_risk:
            same(b, prior_risk[m, str(seed)], "requests frames logical passed m2_hits")
        same(
            r,
            b,
            "passed frames logical live logins m2_hits stale_values after_revocation",
        )
        assert r["passed"] == "1" and r["stale_values"] == r["after_revocation"] == "0"
        assert (
            int(b["requests"]) - int(r["requests"])
            == int(r["expired"])
            == int(b["denied"]) - int(r["denied"])
        )
        if m.startswith("short_") and seed == 38101:
            for arm, row in [("base", b), ("strict", r)]:
                mc = idx[arm, "spot", "spot-" + m]
                same(row, mc, "passed requests expired denied")
                assert mc["ok_bank_get_balance"] == row["live"]
summary = []
for group, ms in [("original", scenarios[:10]), ("short", scenarios[10:])] + [
    (m, [m]) for m in scenarios
]:
    b, r = (
        [x for x in stress if x["scenario"] in ms and x["guard"] == a]
        for a in ("0", "1")
    )
    n, f = total(b, "requests"), total(r, "requests")
    summary.append(
        dict(
            group=group,
            cases=len(b),
            passed=total(r, "passed"),
            before=n,
            after=f,
            saved=n - f,
            pct=round(100 * (n - f) / n, 2),
            live=total(r, "live"),
            denied_before=total(b, "denied"),
            denied_after=total(r, "denied"),
            logins=total(r, "logins"),
            stale=total(r, "stale_values"),
            revoked=total(r, "after_revocation"),
        )
    )
write("pressure-summary.csv", summary)
songs = read(out / "songs.csv")
assert len(songs) == total(songs, "same") == 100
print("Verified 348 MCP trials, 1300 paired stress cases and 100 local song batches.")
