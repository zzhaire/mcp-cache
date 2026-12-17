"""Stress the client veto and protected-cache alternatives, preserving the original tasks."""

from copy import deepcopy
from pathlib import Path
import sys
from policy import experiment
from spot20 import scenario, SCENARIOS
from trial16 import check, local, write
from exp_core.lab.judge import score_row
from stress17 import sample

policy = check.comp.runner.resolve_policy("ours", local.policy("receipts"))


def trial(t, mode):
    with experiment(mode):
        r = check.comp.harness.run_gold(deepcopy(t), policy)
    d = r["delivery"]
    assert not d.get("check_failed")
    return (
        dict(
            passed=int(score_row(r)["passed"]),
            requests=r["requests"],
            stale=d.get("stale", 0),
            revoked=d.get("after_revocation", 0),
        ),
        r,
    )


def stress(out, n):
    rows = []
    base = next(
        t for s, k, t in check.cases("checks") if k == "m3-logout-must-not-serve"
    )
    for m in SCENARIOS[:6] + ("between", "mid_revoke", "price", "stock", "logout"):
        for seed in range(46210, 46210 + n):
            if m == "logout":
                t = deepcopy(base)
                t["turn_gap_s"] = seed % 200
            elif m in SCENARIOS[:6]:
                t = scenario(m, seed)
            else:
                t = sample(m, seed)
            for mode in ("live", "directory", "static", "private", "guard"):
                result, r = trial(t, mode)
                if mode == "live":
                    original = r
                if mode == "guard":
                    for key in [
                        "answers",
                        "writes",
                        "served",
                        "delivery",
                        "fault_hits",
                        "final_state",
                        "logical_calls",
                        "write_attempts",
                        "errors",
                    ]:
                        assert original[key] == r[key], (m, seed, key)
                    assert result["requests"] <= original["requests"]
                    assert result["passed"] and not (
                        result["stale"] or result["revoked"]
                    )
                rows.append(dict(case=m, seed=seed, mode=mode, **result))
    write(out / "stress.csv", rows)


if __name__ == "__main__":
    stress(Path(sys.argv[1]), int(sys.argv[2]))
