"""Verify pair coverage and re-sum counters, retaining the original verdicts."""

import csv
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent


def records(file):
    with (ROOT / file).open() as f:
        return list(csv.DictReader(f))


scripted = records("scripted.csv")
pilot = records("pilot.csv")
assert len(scripted) == 420 and len(pilot) == 21
assert len({r["code_sha256"] for r in scripted + pilot}) == 1
assert len({r["run"] for r in pilot}) == 21
assert all(
    r["status"] == "completed"
    and r["truncated"] == "False"
    and r["input"]
    and r["requested"] == r["resolved"]
    for r in pilot
)
assert all(
    r["audit_measured"] == "True" and r["audit_check_failed"] == "0"
    for r in scripted + pilot
)
summary = []
for group in ["first_six", "read_storm", "all"]:
    rows = [
        r
        for r in pilot
        if group == "all" or (r["case"] == "m2-read-storm") == (group == "read_storm")
    ]
    base = {r["case"]: r for r in rows if r["arm"] == "bare"}
    for arm in ["bare", "original", "revision"]:
        runs = [r for r in rows if r["arm"] == arm]
        assert len(base) == len(runs) and set(base) == {r["case"] for r in runs}
        metrics = (
            "requests",
            "calls",
            "input",
            "output",
            "cached",
            "retries",
            "cli_turns",
            "stale_values",
            "after_revocation",
            "audited_deliveries",
            "reminders",
            "batches",
            "checks",
            "wrong_write",
        )
        data = {k: sum(int(r[k]) for r in runs) for k in metrics}
        for k in ["requests", "calls", "input"]:
            changes = [int(r[k]) / int(base[r["case"]][k]) - 1 for r in runs]
            data[k + "_median_pct_vs_bare"] = round(100 * median(changes), 2)
            data[k + "_pooled_pct_vs_bare"] = round(
                100 * (data[k] / sum(int(b[k]) for b in base.values()) - 1), 2
            )
        summary.append(
            dict(
                group=group,
                arm=arm,
                runs=len(runs),
                passed=sum(r["passed"] == "True" for r in runs),
                review=sum(r["oracle"] == "review" for r in runs),
                **data,
            )
        )
with (ROOT / "pilot-summary.csv").open("w") as f:
    writer = csv.DictWriter(f, fieldnames=list(summary[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(summary)
