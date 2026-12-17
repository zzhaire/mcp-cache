"""Verify paired workload coverage and keep separate denominators."""

import sys
from report import ARMS, HERE, Path
from meter import tasks, read, write
from report_stress import SCENARIOS, SEEDS
from check_mcp import PARALLEL
from team_fault import fault


def collect(out, filename, parts):
    if out == HERE:
        return read(out / filename)
    rows = [r for part in parts for r in read(out / (part + ".csv"))]
    write(out / filename, rows)
    return rows


def index(rows, *keys):
    obj = {tuple(r[k] for k in keys): r for r in rows}
    assert len(obj) == len(rows)
    return obj


def summarize(out):
    serial_arms = ("live", "full", "directory")
    original = collect(out, "original.csv", ["script-" + a for a in ARMS])
    stress = collect(out, "stress.csv", ["stress-" + s for s in SCENARIOS])
    injected = collect(out, "fault.csv", ["fault-" + a for a in serial_arms])
    spots = collect(out, "spot.csv", ["spot-" + a for a in ARMS])
    ts = tasks()
    multi = {k for k, t in ts.items() if t.get("agents")}
    assert len(multi) == 12
    targeted = {k for k, t in ts.items() if fault(t)[0]}
    assert len(targeted) == 16 and multi <= targeted
    assert set(index(injected, "task", "arm")) == {
        (k, a) for k in targeted for a in serial_arms
    }
    reference = {
        r["case"]: r
        for r in read(HERE.parent / "v7/scripted.csv")
        if r["suite"] in ("lab-team-dev", "lab-par") and r["arm"] == "fresh"
    }
    main = index(original, "task", "arm")
    assert set(main) == {(k, a) for k in reference for a in ARMS}
    for k, b in reference.items():
        for a in ARMS:
            r = main[k, a]
            assert r["audited_deliveries"] == b["audited_deliveries"]
            assert int(r["requests"]) + int(r["balance_hits"]) + int(
                r["directory_hits"]
            ) == int(b["requests"])
            if a == "live" or k in ts:
                for field in (
                    "published",
                    "m1_hits",
                    "m2_hits",
                    "m3_hits",
                    "m4_hits",
                    "prefetch",
                ):
                    assert r[field] == b[field], (k, a, field)
    assert len({r["code_sha256"] for r in original + injected + spots}) == 1
    assert all(not int(r["audit_check_failed"]) for r in original + injected + spots)
    trials = index(stress, "mode", "arm", "seed")
    assert set(trials) == {
        (m, a, str(i)) for m in SCENARIOS for a in serial_arms for i in SEEDS
    }
    assert all(int(r["deliveries"]) == 72 for r in stress)
    assert set(index(spots, "suite", "mode", "arm")) == (
        {("serial", s, a) for s in SCENARIOS for a in serial_arms}
        | {("parallel", s, a) for s in PARALLEL for a in ("live", "wave")}
    )
    for r in spots:
        if r["suite"] == "serial":
            v = trials[r["mode"], r["arm"], "91001"]
            for f in (
                "requests",
                "passed",
                "stale_values",
                "after_revocation",
                "balance_hits",
                "directory_hits",
            ):
                assert r[f] == v[f], (r["mode"], r["arm"], f, r[f], v[f])
    summary = []

    def add(group, rows, arms):
        for a in arms:
            g = [r for r in rows if r["arm"] == a]
            totals = {
                f: sum(int(r[f]) for r in g)
                for f in (
                    "passed",
                    "requests",
                    "stale_values",
                    "after_revocation",
                    "balance_hits",
                    "directory_hits",
                )
            }
            if a == "live":
                n = len(g)
                ref = totals["requests"]
                assert (
                    totals["passed"] == n
                    and totals["stale_values"] == totals["after_revocation"] == 0
                )
            assert n == len(g) and n > 0
            summary.append(
                dict(
                    group=group,
                    arm=a,
                    tasks=n,
                    **totals,
                    saved_pct=round(100 * (1 - totals["requests"] / ref), 2),
                    stale_runs=sum(int(r["stale_values"]) > 0 for r in g),
                    revoked_runs=sum(int(r["after_revocation"]) > 0 for r in g),
                )
            )

    add("team", [r for r in original if r["task"] in ts], ARMS)
    add("multi", [r for r in original if r["task"] in multi], ARMS)
    for task in sorted(set(reference) - set(ts)):
        add(task, [r for r in original if r["task"] == task], ARMS)
    add("expiry", injected, serial_arms)
    add("expiry_multi", [r for r in injected if r["task"] in multi], serial_arms)
    for s in SCENARIOS:
        add(s, [r for r in stress if r["mode"] == s], serial_arms)
    for s in PARALLEL:
        add(
            "parallel_" + s,
            [r for r in spots if r["mode"] == s and r["suite"] == "parallel"],
            ("live", "wave"),
        )
    write(out / "summary.csv", summary)
    print(
        f"Verified {len(original)} original, {len(injected)} expiry, {len(spots)} spot MCP runs and {len(stress)} in-process trials."
    )


if __name__ == "__main__":
    summarize(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
