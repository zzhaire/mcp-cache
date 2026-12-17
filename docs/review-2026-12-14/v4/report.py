"""Validate all paired observations and export totals. Fail on incomplete runs."""

import csv
from pathlib import Path
import sys

from check import OUTPUT
from summarize import EXPECTED, FIELDS, write


def compile_round(root, arms, name):
    rows = []
    for part in ("checks", "extra", "transfer", "mixed"):
        for arm in arms:
            with (root / f"{part}-{arm}.csv").open() as f:
                for row in csv.DictReader(f):
                    assert row["arm"] == arm and row["audit_measured"] == "True"
                    for k in ("notifications", "header_checks", "audit_check_failed"):
                        assert int(row[k]) == 0
                    rows.append(row)
    assert len({r["code_sha256"] for r in rows}) == 1
    assert (
        len(rows)
        == len({(r["suite"], r["case"], r["arm"]) for r in rows})
        == sum(EXPECTED.values()) * len(arms)
    )
    summary = []
    for suite, count in [*EXPECTED.items(), ("development", 90)]:
        group = [
            r
            for r in rows
            if (
                r["suite"] not in ("probe", "mixed")
                if suite == "development"
                else r["suite"] == suite
            )
        ]
        keys = {(r["suite"], r["case"]) for r in group}
        assert len(keys) == count
        for arm in arms:
            paired = [r for r in group if r["arm"] == arm]
            assert len(paired) == count
            totals = {k: sum(int(r[k]) for r in paired) for k in FIELDS}
            summary.append(dict(suite=suite, arm=arm, runs=count, **totals))
    write(OUTPUT / f"{name}.csv", rows)
    write(
        OUTPUT / ("summary.csv" if name == "scripted" else "iterations-summary.csv"),
        summary,
    )
    return rows


if __name__ == "__main__":
    src = Path(sys.argv[1])
    compile_round(src / "r1", ("adaptive", "explicit", "live"), "iterations")
    compile_round(
        src / "r2", ("bare", "original", "live", "precise", "no_pin"), "scripted"
    )
