"""Regression check for changes to prompt boundaries and dispatch. No model calls."""

from pathlib import Path
from collections import Counter
import csv, sys
from unittest.mock import patch
from model_runs import check, config, HERE
from focus import focused
from planning import prepare, SEP
from group_plan import prepare_group
from route import routed

PARTS = ("checks", "mixed", "extra", "transfer")


def run(out, part):
    original = check.agent
    n = Counter()

    def factory(task):
        actor = original(task)

        def wrap(model, context, trace, **options):
            for arm in (
                "plan",
                "direct",
                "session",
                "ledger",
                "page",
                "focus",
                "group",
                "route",
            ):
                if arm == "route":
                    edited = routed(context)
                elif arm == "focus":
                    edited = focused(context)
                elif arm == "group":
                    edited = prepare_group(context)
                else:
                    edited = prepare(context, arm)
                assert (
                    SEP in context
                    and edited.partition(SEP)[2] == context.partition(SEP)[2]
                )
                assert edited.startswith(context.partition(SEP)[0])
                n[arm] += int(edited != context)
            n["decisions"] += 1
            return actor(model, focused(context), trace, **options)

        return wrap

    with (
        patch.object(check, "client_policy", lambda _: config("receipts")),
        patch.object(check, "agent", factory),
    ):
        check.run(part, "focus", out)
    print(part, dict(n), flush=True)


def verify(out):
    def read(p):
        with p.open() as f:
            return list(csv.DictReader(f))

    rows = [r for part in PARTS for r in read(out / f"{part}-focus.csv")]
    base = {
        (r["suite"], r["case"]): r
        for r in read(HERE.parent / "v7/scripted.csv")
        if r["arm"] == "fresh"
    }
    assert len(rows) == len(base) == 105
    for r in rows:
        b = base.pop((r["suite"], r["case"]))
        for k in (
            "passed",
            "requests",
            "stale_values",
            "after_revocation",
            "prefetch",
            "published",
            "m1_hits",
            "m2_hits",
            "m3_hits",
            "m4_hits",
            "audit_check_failed",
            "audited_deliveries",
            "notifications",
            "header_checks",
            "code_sha256",
        ):
            assert r[k] == b[k], (r["case"], k, r[k], b[k])
    with (out / "replay.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print("Matched", len(rows), "scripted trajectories")


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if len(sys.argv) == 2:
        verify(root)
    else:
        run(root, sys.argv[2])
