"""New stress seeds with freshness and dependencies withheld from the host."""

import csv
import sys
from pathlib import Path
from unittest.mock import patch

import check


def run(out, start):
    runner = check.comp.runner
    task = runner.run_task

    def annotations(*args, **kwargs):
        kwargs["lab_options"] = {**kwargs["lab_options"], "contract": "annotations"}
        return task(*args, **kwargs)

    with (
        patch.object(runner, "run_task", annotations),
        patch.object(check, "SEEDS", range(start, start + 8)),
    ):
        check.run("mixed", "no_pin", out / str(start))


if __name__ == "__main__":
    out = Path(sys.argv[1])
    if sys.argv[2] != "export":
        run(out, int(sys.argv[2]))
    else:
        rows = []
        for start in range(92340, 92372, 8):
            with (out / str(start) / "mixed-no_pin.csv").open() as f:
                rows.extend(csv.DictReader(f))
        assert len(rows) == len(set(r["case"] for r in rows)) == 32
        assert all(
            r["audit_measured"] == "True" and r["audit_check_failed"] == "0"
            for r in rows
        )
        with (check.OUTPUT / "limited.csv").open("w") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(
            {
                k: sum(int(r[k]) for r in rows)
                for k in [
                    "passed",
                    "requests",
                    "audited_deliveries",
                    "prefetch",
                    "m2_hits",
                    "stale_values",
                    "after_revocation",
                ]
            }
        )
