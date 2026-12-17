"""Exercise the same Host plan on independent synthetic cases in the local Lab."""

from copy import deepcopy
from pathlib import Path
from collections import Counter
from unittest.mock import patch
import sys
from physical23 import Stage
from routes19 import Roster
from causal23 import POLICY
from guard import logged_out
from trial16 import check, local, write
from spot20 import SCENARIOS, scenario
from stress17 import sample
from exp_core.lab.judge import score_row


def attempt(t):
    init = local.Access.__init__
    ts = local.TurnScript
    old = ts.__init__
    take = ts.next_calls
    record = ts.record
    access = None
    turns = iter(t["turns"])
    stats = Counter()
    roster = Roster()

    def capture(a, *args, **kw):
        nonlocal access
        init(a, *args, **kw)
        access = a

    def begin(script, *args, **kw):
        old(script, *args, **kw)
        script.plan = Stage(
            next(turns), set(access.lab_contract), "joint", stats, roster
        )

    def before(script):
        calls = take(script)
        if not calls or script._recovering:
            return calls
        return script.plan.before(calls, access)

    def save(script, calls, results):
        ops, vals, retry = script.plan.after(calls, results)
        record(script, ops, vals)
        if retry:
            script.queue.insert(0, (retry, False))

    with (
        patch.object(local.Access, "__init__", capture),
        logged_out(),
        patch.object(ts, "__init__", begin),
        patch.object(ts, "next_calls", before),
        patch.object(ts, "record", save),
    ):
        return check.comp.harness.run_gold(deepcopy(t), POLICY), stats


def main(root, count):
    rows = []
    logout = next(
        t for s, k, t in check.cases("checks") if k == "m3-logout-must-not-serve"
    )
    for m in SCENARIOS[:6] + ("between", "mid_revoke", "price", "stock", "logout"):
        for seed in range(67190, 67190 + count):
            if m == "logout":
                t = deepcopy(logout)
                t["turn_gap_s"] = seed % 200
            elif m in SCENARIOS[:6]:
                t = scenario(m, seed)
            else:
                t = sample(m, seed)
            with logged_out():
                before = check.comp.harness.run_gold(deepcopy(t), POLICY)
            after, stats = attempt(t)
            diff = [
                x
                for x in (
                    "answers",
                    "served",
                    "delivery",
                    "final_state",
                    "write_attempts",
                    "fault_hits",
                    "writes",
                    "logical_calls",
                    "requests",
                    "errors",
                )
                if before[x] != after[x]
            ]
            d = after["delivery"]
            rows.append(
                dict(
                    scenario=m,
                    seed=seed,
                    passed=int(score_row(after)["passed"]),
                    paid=after["requests"],
                    base=before["requests"],
                    edits=sum(stats.values()),
                    stale=d.get("stale", 0),
                    revoked=d.get("after_revocation", 0),
                    check_failed=int(bool(d.get("check_failed"))),
                    differences="|".join(diff),
                )
            )
    write(root / "stress.csv", rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]))
