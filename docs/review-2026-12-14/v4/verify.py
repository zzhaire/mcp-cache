"""Audit the paired pilot and the archived scripted/pressure data."""

import csv
import json
from pathlib import Path
import sys
from unittest.mock import patch

from claude_check import ARMS, pilot
from check import HERE, client_policy
from summarize import write, EXPECTED, FIELDS


def read(name):
    with (HERE / name).open() as f:
        return list(csv.DictReader(f))


def export(root, filename, arms):
    with patch.object(pilot, "ARMS", arms):
        pilot.export(root, HERE / filename)
    out = read(filename)
    assert len(out) == len(pilot.CASES) * len(arms)
    for row in out:
        p = root / row["case"] / row["arm"] / (row["run"] + ".result.json")
        raw = json.loads(p.read_text())
        for name in (
            "prefetch_requests",
            "prefetch_published",
            "publish_results_count",
            "read_calls",
        ):
            row[name] = raw[name]
    write(HERE / filename, out)


def verify():
    for arm, config in (("live", "client-live"), ("no_pin", "client-unpinned")):
        assert client_policy(arm) == json.loads(
            Path(f"configs/experiments/{config}.json").read_text()
        )
    scripts = read("scripted.csv")
    limited = read("limited.csv")
    current = read("pilot.csv")
    hint = read("hint.csv")
    assert len(scripts) == 525 and len(current) == 14 and len(hint) == 7
    assert len({r["run"] for r in current + hint}) == 21
    assert len(limited) == len(set(r["case"] for r in limited)) == 32
    assert len({r["code_sha256"] for r in scripts + current + limited + hint}) == 1
    for row in scripts + read("iterations.csv") + current + hint + limited:
        assert row["audit_measured"] == "True" and int(row["audit_check_failed"]) == 0
        assert not int(row.get("batches", row.get("notifications")))
        assert not int(row.get("checks", row.get("header_checks")))
    for detail, summary, arms in (
        (scripts, "summary.csv", 5),
        (read("iterations.csv"), "iterations-summary.csv", 3),
    ):
        assert (
            len(detail)
            == len({(r["suite"], r["case"], r["arm"]) for r in detail})
            == sum(EXPECTED.values()) * arms
        )
        for total in read(summary):
            part = [
                r
                for r in detail
                if r["arm"] == total["arm"]
                and (
                    r["suite"] not in ("mixed", "probe")
                    if total["suite"] == "development"
                    else r["suite"] == total["suite"]
                )
            ]
            assert len(part) == int(total["runs"])
            for k in FIELDS:
                assert int(total[k]) == sum(int(r[k]) for r in part)
    for r in current + hint:
        assert r["status"] == "completed" and r["truncated"] == "False"
        assert r["requested"] == r["resolved"] and int(r["input"]) > 0
    totals = []
    for group in ("all", "other_six", "read_storm"):
        for arm in ("live", "precise", "turn_hint"):
            runs = (
                hint if arm == "turn_hint" else [r for r in current if r["arm"] == arm]
            )
            assert len(runs) == len(pilot.CASES) and set(pilot.CASES) == {
                r["case"] for r in runs
            }
            rows = [
                r
                for r in runs
                if group == "all"
                or (group == "read_storm") == (r["case"] == "m2-read-storm")
            ]
            metrics = "requests calls input output cached retries stale_values after_revocation audited_deliveries wrong_write prefetch_requests prefetch_published publish_results_count".split()
            totals.append(
                dict(
                    group=group,
                    arm=arm,
                    runs=len(rows),
                    passed=sum(r["passed"] == "True" for r in rows),
                    review=sum(r["oracle"] == "review" for r in rows),
                    **{k: sum(int(r[k]) for r in rows) for k in metrics},
                )
            )
    write(HERE / "pilot-summary.csv", totals)
    pressure = read("pressure.csv")
    assert len(pressure) == 200
    for i in range(100):
        a, b = [r for r in pressure if int(r["seed"]) == i]
        assert (a["arm"], b["arm"]) == ("original", "precise")
        assert all(a[k] == b[k] for k in ("attempts", "denied", "changes", "flips"))
        assert b["attempts"] == b["backend"] == "1000" and all(
            int(b[k]) == 0 for k in ("stale", "after_denial", "false_denial")
        )
    print(
        "Verified 840 scripted runs, 32 limited runs, 200 scheduler sequences and 21 model runs."
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        root = Path(sys.argv[1])
        export(root, "pilot.csv", ARMS)
        export(root / "hint", "hint.csv", ("precise",))
    verify()
