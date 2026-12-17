"""Check paired input coverage and publish raw observations and separate tables."""

import csv
import sys
from pathlib import Path
from policies import ARMS
from sequential_stress import ROUNDS, SCENARIOS, HERE
from summarize import EXPECTED, write
from spot import PAIRS


def read(file):
    with file.open() as f:
        return list(csv.DictReader(f))


def totals(rows, keys):
    return {k: sum(int(r[k]) for r in rows) for k in keys.split()}


def summarize_risk(rows, out):
    assert (
        len(rows)
        == len({(r["scenario"], r["seed"], r["arm"]) for r in rows})
        == len(SCENARIOS) * 100 * len(ARMS)
    )
    summary = []
    for kind in SCENARIOS:
        part = [r for r in rows if r["scenario"] == kind]
        ref = {r["seed"]: r["events"] for r in part if r["arm"] == "fresh"}
        for arm in ARMS:
            g = [r for r in part if r["arm"] == arm]
            assert len(g) == 100 and ref == {r["seed"]: r["events"] for r in g}
            t = totals(
                g,
                "passed answer_passed correct_turns requests events hits stale revoked",
            )
            if arm == "fresh":
                assert (
                    t["passed"] == 100
                    and t["correct_turns"] == ROUNDS * 100
                    and t["stale"] == t["revoked"] == 0
                )
                base = t["requests"]
            assert all(
                (r["answer_passed"] == "1") == (int(r["correct_turns"]) == ROUNDS)
                for r in g
            )
            bad = sum(
                r["answer_passed"] != "1"
                or int(r["stale"]) > 0
                or int(r["revoked"]) > 0
                for r in g
            )
            assert t["passed"] == len(g) - bad
            summary.append(
                dict(
                    scenario=kind,
                    arm=arm,
                    tasks=len(g),
                    **t,
                    turns=len(g) * ROUNDS,
                    turn_pct=round(t["correct_turns"] / ROUNDS, 2),
                    affected=sum(int(r["events"]) > 0 for r in g),
                    saved_pct=round(100 * (1 - t["requests"] / base), 2),
                    stale_runs=sum(int(r["stale"]) > 0 for r in g),
                    revoked_runs=sum(int(r["revoked"]) > 0 for r in g),
                    clean_passed=len(g) - bad,
                )
            )
    write(out / "risk-summary.csv", summary)


def verify_spot(rows, risks):
    expected = {(s, f"seq-{s}-{i}", a) for s, i in PAIRS for a in ARMS}
    assert len(rows) == len(expected)
    index = {
        (r["scenario"], "seq-" + r["scenario"] + "-" + r["seed"], r["arm"]): r
        for r in risks
    }
    for r in rows:
        key = r["suite"], r["case"], r["arm"]
        expected.remove(key)
        assert r["audit_measured"] == "True" and r["audit_check_failed"] == "0"
        for k, field in zip(
            ("passed", "requests", "stale_values", "after_revocation", "window_hits"),
            ("passed", "requests", "stale", "revoked", "hits"),
            strict=True,
        ):
            assert r[k] == index[key][field], (key, k)


def compare(rows, risks, out):
    # For parallel tasks use the measured shared branch once per case.
    paired = read(out / "parallel.csv")
    names = {"lab-par-overlap", "lab-par-control"}
    assert len(paired) == 4
    data = []
    for arm in ARMS:
        part = [
            r for r in rows if r["arm"] == arm and r["suite"] not in ("probe", "mixed")
        ]
        by_case = {r["case"]: r for r in part}
        assert len(by_case) == 90
        for name in names:
            base, joint = [r for r in paired if r["case"] == name]
            assert base["mode"] == "base" and joint["mode"] == "joint"
            assert joint["code"] == base["code"] == by_case[name]["code_sha256"]
            assert base["requests"] == by_case[name]["requests"]
            assert joint["stale"] == joint["revoked"] == "0" and joint["passed"] == "1"
            by_case[name] = joint
        t = totals(by_case.values(), "requests passed bank_rpc")
        if arm == "fresh":
            ref = t["requests"]
        row = dict(
            arm=arm,
            runs=len(part),
            **t,
            saved=ref - t["requests"],
            vs_assisted_pct=round(100 * (t["requests"] / 1734 - 1), 2),
        )
        for scenario in ("rare", "frequent", "random_revoke", "last_revoke"):
            g = [r for r in risks if r["scenario"] == scenario and r["arm"] == arm]
            row[scenario + "_passed"] = sum(int(r["passed"]) for r in g)
            row[scenario + "_requests"] = sum(int(r["requests"]) for r in g)
        data.append(row)
    write(out / "comparison.csv", data)


def summarize_tasks(rows, out):
    assert (
        len(rows)
        == len({(r["suite"], r["case"], r["arm"]) for r in rows})
        == sum(EXPECTED.values()) * len(ARMS)
    )
    assert len({r["code_sha256"] for r in rows}) == 1
    assert all(
        r["audit_measured"] == "True"
        and not any(
            int(r[k]) for k in ("audit_check_failed", "notifications", "header_checks")
        )
        for r in rows
    )
    baseline = {
        (r["suite"], r["case"]): r
        for r in read(HERE.parent / "v5" / "scripted.csv")
        if r["arm"] == "receipts"
    }
    serial = {
        r["task"]
        for r in read(HERE.parent / "v6" / "coverage.csv")
        if int(r["reference_calls"])
        and r["task"] not in ("lab-par-overlap", "lab-par-control")
    }
    assert len(serial) == 58
    for arm in ARMS:
        arm_rows = [r for r in rows if r["arm"] == arm]
        assert set(baseline) == {(r["suite"], r["case"]) for r in arm_rows}
        for r in arm_rows:
            if (
                arm == "fresh"
                or r["suite"] not in ("mixed", "probe")
                and r["case"] not in serial
            ):
                v = baseline[(r["suite"], r["case"])]
                for k in (
                    "requests",
                    "passed",
                    "stale_values",
                    "after_revocation",
                    "prefetch",
                    "published",
                ):
                    assert v[k] == r[k], (arm, r["case"], k, v[k], r[k])
    stats = []
    for suite, size in [("development", 90), ("sequential", 58), *EXPECTED.items()]:

        def select(r):
            if suite == "development":
                return r["suite"] not in ("probe", "mixed")
            if suite == "sequential":
                return r["case"] in serial and r["suite"] not in ("probe", "mixed")
            return r["suite"] == suite

        group = [r for r in rows if select(r)]
        for arm in ARMS:
            part = [r for r in group if r["arm"] == arm]
            assert len(part) == size
            t = totals(
                part,
                "passed requests bank_demands bank_rpc window_hits detected stale_values after_revocation prefetch published m1_hits m2_hits m3_hits m4_hits audited_deliveries",
            )
            if arm == "fresh":
                ref = t
            stats.append(
                dict(
                    suite=suite,
                    arm=arm,
                    runs=len(part),
                    **t,
                    saved_pct=round(100 * (1 - t["requests"] / ref["requests"]), 2),
                    vs_assisted_pct=(
                        round(100 * (t["requests"] / 1734 - 1), 2)
                        if suite == "development"
                        else ""
                    ),
                    clean_passed=sum(
                        r["passed"] == "1"
                        and not int(r["stale_values"])
                        and not int(r["after_revocation"])
                        for r in part
                    ),
                )
            )
    write(out / "summary.csv", stats)


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    if len(sys.argv) > 1:
        risks = [r for k in SCENARIOS for r in read(folder / f"risk-{k}.csv")]
        summarize_risk(risks, folder)
        write(folder / "stress.csv", risks)
        if len(sys.argv) > 2:
            sys.exit(0)
        tasks = [
            r
            for p in ("checks", "extra", "transfer", "mixed")
            for a in ARMS
            for r in read(folder / f"{p}-{a}.csv")
        ]
        summarize_tasks(tasks, folder)
        write(folder / "scripted.csv", tasks)
        spots = [r for a in ARMS for r in read(folder / f"spot-{a}.csv")]
        write(folder / "spot.csv", spots)
    else:
        risks = read(folder / "stress.csv")
        tasks = read(folder / "scripted.csv")
        summarize_risk(risks, folder)
        summarize_tasks(tasks, folder)
        spots = read(folder / "spot.csv")
    verify_spot(spots, risks)
    compare(tasks, risks, folder)
    print(
        f"Verified {len(tasks)} scripted MCP runs, 4 parallel runs, {len(spots)} MCP spot checks and {len(risks)} in-process stress trials."
    )
