"""Recalculate paired costs from the archived, measured trajectories."""

from local import read, write, Path, sys, HERE, ARMS
from meter import tasks
from static_stress import MODES, SEEDS


def collect(folder, title, parts):
    if folder == HERE:
        return read(folder / title)
    rows = [r for part in parts for r in read(folder / (part + ".csv"))]
    write(folder / title, rows)
    return rows


def index(rows, *cols):
    result = {tuple(r[c] for c in cols): r for r in rows}
    assert len(result) == len(rows)
    return result


def tables(folder):
    main = collect(
        folder,
        "scripted.csv",
        [p + "-" + a for p in ("checks", "extra", "mixed", "transfer") for a in ARMS],
    )
    synthetic = collect(folder, "stress.csv", ["risk-" + m for m in MODES])
    spot = collect(folder, "spot.csv", ["spot-" + a for a in ARMS])
    variants = ("current", "shared", "protected")
    expiry = collect(folder, "expiry.csv", ["expiry-" + a for a in variants])
    fault = index(expiry, "case", "variant")
    assert len(fault) == 48
    for r in expiry:
        b = fault[r["case"], "current"]
        assert r["balance_rpc"] == b["balance_rpc"]
        if r["variant"] == "shared":
            assert int(r["requests"]) + int(r["avoided"]) == int(b["requests"])
            for k in (
                "passed",
                "shop_detail",
                "published",
                "prefetch",
                "public_rpc",
                "stale_values",
                "after_revocation",
            ):
                assert r[k] == b[k], (r["case"], k)
    ref = index(
        [r for r in read(HERE.parent / "v7/scripted.csv") if r["arm"] == "fresh"],
        "suite",
        "case",
    )
    full = index(main, "suite", "case", "variant")
    assert len(ref) == 105 and set(full) == {(*key, a) for key in ref for a in ARMS}
    assert len({r["code_sha256"] for r in main + spot + expiry}) == 1
    for r in main + spot + expiry:
        assert r["audit_measured"] == "True" and not any(
            int(r[k]) for k in ("header_checks", "notifications", "audit_check_failed")
        )
    checks = "passed requests catalog m1_hits m2_hits m3_hits m4_hits prefetch published stale_values after_revocation audited_deliveries code_sha256".split()
    for key, old in ref.items():
        b = full[(*key, "current")]
        for k in checks:
            assert b[k] == old[k], (key, k, b[k], old[k])
        for a in ARMS:
            r = full[(*key, a)]
            assert r["balance_rpc"] == old["bank_rpc"], (key, a)
            if a not in ("shared", "private"):
                continue
            for k in checks + ["public_rpc", "shop_detail", "publish_bytes"]:
                if k in ("requests", "audited_deliveries"):
                    continue
                assert r[k] == b[k], (key, a, k, r[k], b[k])
            for k in ("requests", "shop_list", "audited_deliveries"):
                assert int(r[k]) + int(r["avoided"]) == int(b[k]), (key, a, k)
    risk = index(synthetic, "mode", "seed", "variant")
    assert set(risk) == {(m, str(i), a) for m in MODES for a in ARMS for i in SEEDS}
    for r in main + synthetic + spot + expiry:
        if r["variant"] in ("shared", "private"):
            assert (
                r["planned"] == r["verified"]
                and not int(r["unchecked"])
                and not int(r["mismatch"])
            ), r
    assert set(index(spot, "suite", "variant")) == {(m, a) for m in MODES for a in ARMS}
    for r in spot:
        v = risk[r["suite"], str(SEEDS.start), r["variant"]]
        for (
            k
        ) in "passed requests stale_values after_revocation avoided planned verified mismatch unchecked unsafe_hits m2_hits".split():
            assert r[k] == v[k], (r["suite"], r["variant"], k)
        assert r["balance_rpc"] == "12"
    for r in synthetic:
        b = risk[r["mode"], r["seed"], "current"]
        assert r["events"] == b["events"]
        if r["variant"] in ("current", "shared", "private"):
            assert (
                int(r["passed"])
                and not int(r["stale_values"])
                and not int(r["after_revocation"])
            )
            assert int(r["requests"]) + int(r["avoided"]) == int(b["requests"])
            assert int(r["deliveries"]) + int(r["avoided"]) == int(b["deliveries"])
    results = []

    def add(group, data, n, stress=False, arms=ARMS):
        for a in arms:
            rows = [r for r in data if r["variant"] == a]
            assert len(rows) == n
            columns = "passed requests stale_values after_revocation avoided planned verified unsafe_hits m2_hits "
            columns += (
                "answers_ok deliveries"
                if stress
                else "balance_rpc public_rpc shop_list shop_detail published prefetch m1_hits m3_hits m4_hits audited_deliveries"
            )
            t = {k: sum(int(x[k]) for x in rows) for k in columns.split()}
            if a == "current":
                base = t
            saved = base["requests"] - t["requests"]
            result = dict(
                group=group,
                variant=a,
                n=n,
                passed=t.pop("passed"),
                requests=t["requests"],
                saved=saved,
                saved_pct=round(100 * saved / base["requests"], 2),
                stale_runs=sum(int(x["stale_values"]) > 0 for x in rows),
                revoked_runs=sum(int(x["after_revocation"]) > 0 for x in rows),
            )
            if not stress:
                result.update(
                    non_balance=t["requests"] - t["balance_rpc"],
                    non_balance_saved_pct=round(
                        100 * saved / (base["requests"] - base["balance_rpc"]), 2
                    ),
                )
            results.append({**result, **t})

    team = tasks()
    dev = [r for r in main if r["suite"] not in ("mixed", "probe")]
    add("development", dev, 90)
    add("team", [r for r in dev if r["case"] in team], 20)
    add(
        "multi_agent_team",
        [r for r in dev if team.get(r["case"], {}).get("agents")],
        12,
    )
    for suite, n in (("lab-stress", 30), ("lab-gain", 5), ("mixed", 8), ("probe", 7)):
        add(suite, [r for r in main if r["suite"] == suite], n)
    add("team_expiry", expiry, 16, arms=variants)
    write(folder / "summary.csv", results)
    results.clear()
    add("total", synthetic, len(MODES) * len(SEEDS), True)
    for m in MODES:
        add(m, [r for r in synthetic if r["mode"] == m], len(SEEDS), True)
    write(folder / "risk-summary.csv", results)
    print(
        len(main),
        "original MCP runs,",
        len(expiry),
        "expiry trials,",
        len(synthetic),
        "stress trials,",
        len(spot),
        "MCP cross-checks verified",
    )


if __name__ == "__main__":
    tables(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
