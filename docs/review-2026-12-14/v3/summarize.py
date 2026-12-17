"""Reconcile the comparison. One row per fixture and arm, never drop failures."""

import argparse
import csv
from pathlib import Path
from statistics import median

ARMS = ("bare", "original", "validated", "revision")
FIELDS = (
    "passed",
    "requests",
    "catalog",
    "m1_hits",
    "m2_hits",
    "m3_hits",
    "m4_hits",
    "prefetch",
    "published",
    "stale_values",
    "after_revocation",
    "audited_deliveries",
    "notifications",
    "notification_bytes",
    "header_checks",
    "header_bytes",
    "resets",
    "reminders",
    "publish_bytes",
    "body_bytes",
)
EXPECTED = {
    "lab": 10,
    "lab-stress": 30,
    "smoke-v6": 18,
    "lab-par": 3,
    "lab-team-dev": 20,
    "lab-long": 2,
    "lab-gain": 5,
    "lab-session": 2,
    "probe": 7,
    "mixed": 8,
}


def write(path, rows):
    with path.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def summary(source, destination):
    rows = []
    for part in ("checks", "extra", "transfer", "mixed"):
        for arm in ARMS:
            with (source / f"{part}-{arm}.csv").open() as f:
                for r in csv.DictReader(f):
                    assert r["arm"] == arm
                    assert (
                        r["audit_measured"] == "True"
                        and int(r["audit_check_failed"]) == 0
                    )
                    rows.append(r)
    assert len({r["code_sha256"] for r in rows}) == 1
    assert (
        len(rows)
        == len({(r["suite"], r["case"], r["arm"]) for r in rows})
        == sum(EXPECTED.values()) * 4
    )
    totals = []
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
        reference = {
            r["case"]: int(r["requests"]) for r in group if r["arm"] == "original"
        }
        for arm in ARMS:
            subset = [r for r in group if r["arm"] == arm]
            assert len(subset) == count and set(reference) == {
                r["case"] for r in subset
            }
            deltas = [int(r["requests"]) - reference[r["case"]] for r in subset]
            ratios = [100 * d / reference[r["case"]] for d, r in zip(deltas, subset)]
            totals.append(
                dict(
                    suite=suite,
                    arm=arm,
                    runs=len(subset),
                    **{k: sum(int(r[k]) for r in subset) for k in FIELDS},
                    more=sum(d > 0 for d in deltas),
                    equal=deltas.count(0),
                    fewer=sum(d < 0 for d in deltas),
                    median_pct_vs_original=round(median(ratios), 2),
                )
            )
    destination.mkdir(parents=True, exist_ok=True)
    write(destination / "scripted.csv", rows)
    write(destination / "summary.csv", totals)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("destination", type=Path)
    args = p.parse_args()
    summary(args.source, args.destination)
