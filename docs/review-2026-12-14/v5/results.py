"""Aggregate the fixed replay separately from the opt-in query planner."""

import sys
import csv
import re
import json
from pathlib import Path
from unittest.mock import patch
import os
from study import HERE, pilot
from summarize import FIELDS, EXPECTED, write
from trace_check import decisions

OUTPUT = Path(os.getenv("REPLAY_OUTPUT", HERE))

ARMS = ("previous", "receipts", "demand", "one_step")


def load(f):
    with f.open() as stream:
        return list(csv.DictReader(stream))


def replay(folder):
    all_rows = []
    for part in ("transfer", "checks", "extra", "mixed"):
        for arm in ARMS:
            subset = load(folder / f"{part}-{arm}.csv")
            assert all(r["arm"] == arm for r in subset)
            all_rows.extend(subset)
    write(OUTPUT / "scripted.csv", all_rows)


def model(root):
    path = OUTPUT / "pilot.csv"
    with patch.object(pilot, "ARMS", ("receipts", "demand")):
        pilot.export(root, path)
    rows = load(path)
    storm = []
    for r in rows:
        p = root / r["case"] / r["arm"] / (r["run"] + ".result.json")
        raw = json.loads(p.read_text())
        for k in (
            "prefetch_requests",
            "prefetch_recalled",
            "prefetch_published",
            "publish_results_count",
            "published_results_used",
            "published_only_steps",
            "read_calls",
        ):
            r[k] = raw[k]
        r["session_echo_turns"] = sum(
            bool(re.search(r"\b\w+-session-\d+", t)) for t in raw["turn_answers"]
        )
        if r["case"] == "m2-read-storm":
            for i, ct in enumerate(decisions(p.with_suffix("").with_suffix(".jsonl"))):
                storm.append(
                    dict(
                        arm=r["arm"],
                        turn=i + 1,
                        **{
                            k: ct[k]
                            for k in (
                                "checking",
                                "savings",
                                "travel",
                                "shop_get_item",
                                "shop_list_orders",
                            )
                        },
                    )
                )
    assert len(rows) == 14 and len(storm) == 12
    write(path, rows)
    write(OUTPUT / "storm.csv", storm)


def verify_scripts():
    s = load(OUTPUT / "scripted.csv")
    l = load(OUTPUT / "limited.csv")
    assert (
        len(s)
        == len({(r["suite"], r["case"], r["arm"]) for r in s})
        == len(ARMS) * sum(EXPECTED.values())
    )
    assert len(l) == len({r["case"] for r in l}) == 32
    assert len(set(r["code_sha256"] for r in s + l)) == 1
    assert all(
        r["audit_measured"] == "True"
        and not any(
            int(r[k]) for k in ["audit_check_failed", "notifications", "header_checks"]
        )
        for r in s + l
    )
    totals = []
    for suite, n in [*EXPECTED.items(), ("development", 90)]:
        group = [
            r
            for r in s
            if (
                r["suite"] not in ("mixed", "probe")
                if suite == "development"
                else r["suite"] == suite
            )
        ]
        assert len(set((r["suite"], r["case"]) for r in group)) == n
        for arm in ARMS:
            paired = [r for r in group if r["arm"] == arm]
            assert len(paired) == n
            totals.append(
                dict(
                    suite=suite,
                    arm=arm,
                    runs=n,
                    **{k: sum(int(r[k]) for r in paired) for k in FIELDS},
                )
            )
    write(OUTPUT / "summary.csv", totals)
    assert all(
        int(r["passed"]) and int(r["stale_values"]) == int(r["after_revocation"]) == 0
        for r in l
    )
    p = load(OUTPUT / "plans.csv")
    assert len(p) == 3 and all(
        r["fields_equal"] == r["planned_pass"] == r["base_pass"] == "1"
        and r["code"] == s[0]["code_sha256"]
        for r in p
    )
    stress = load(OUTPUT / "pressure.csv")
    assert len(stress) == 100 and all(
        int(r["attempts"]) == int(r["backend"]) == 1000
        and all(int(r[k]) == 0 for k in ["stale", "after_denial", "false_denial"])
        for r in stress
    )
    print(
        "Checked 420 scripted trials, 32 limited-metadata cases, 100000 random requests and three paired collection plans."
    )
    return s[0]["code_sha256"]


def verify_model(code):
    rows = load(OUTPUT / "pilot.csv")
    assert len(rows) == len({r["run"] for r in rows}) == 14
    assert all(
        r["status"] == "completed"
        and r["requested"] == r["resolved"]
        and r["truncated"] == "False"
        and r["code_sha256"] == code
        and r["audit_measured"] == "True"
        and r["audit_check_failed"] == r["checks"] == r["batches"] == "0"
        for r in rows
    )
    totals = []
    for arm in ("receipts", "demand"):
        g = [r for r in rows if r["arm"] == arm]
        assert {r["case"] for r in g} == set(pilot.CASES)
        metrics = "requests calls input output retries stale_values after_revocation wrong_write publish_results_count published_results_used published_only_steps prefetch_requests prefetch_recalled prefetch_published session_echo_turns".split()
        totals.append(
            dict(
                arm=arm,
                passed=sum(r["passed"] == "True" for r in g),
                review=sum(r["oracle"] == "review" for r in g),
                **{k: sum(int(r[k]) for r in g) for k in metrics},
            )
        )
    write(OUTPUT / "pilot-summary.csv", totals)
    print("Checked 14 Claude trajectories.")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        replay(Path(sys.argv[1]))
    code = verify_scripts()
    if len(sys.argv) > 2:
        model(Path(sys.argv[2]))
    if (OUTPUT / "pilot.csv").exists():
        verify_model(code)
