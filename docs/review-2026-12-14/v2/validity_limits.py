"""Local counterexamples for demand-repeat, with the normal Host and MCP server.

Run from experiments with .venv/bin/python docs/review-2026-12-14/v2/validity_limits.py.
Only the in-memory task fixture and the scripted agent vary. No model calls.
"""

import copy
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from exp_core import runner
from exp_core.lab import harness
from exp_core.lab.evaluation import SEED, delivery_counts
from exp_core.lab.selfcheck import scripted_agent


def scenario(case, tasks):
    if case in ("separate", "batch", "no_second_read"):
        t = copy.deepcopy(tasks["time-midturn-contract-drift"])
        first = t["gold"][0]
        if case == "batch":
            first["steps"][1:] = [sum(first["steps"][1:], [])]
        elif case == "no_second_read":
            first["steps"].pop()
            first["answer"] = first["answer"].replace("c2[balance]", "c1[balance]")
        return t
    t = copy.deepcopy(tasks["lab-repeat-read"])
    t["turns"] = t["turns"][:1] + [
        "Read checking, then read savings. Tell me the two balances."
    ]
    t["gold"] = t["gold"][:2]
    checking, savings, _ = t["gold"][1]["steps"][0]
    t["gold"][1] = {
        "steps": [[checking], [savings]],
        "answer": "checking {chk[balance]}, savings {sav[balance]}",
    }
    # The first turn populates both cache entries. The third balance read
    # is checking in turn two. Change the other key before it is requested.
    event = (
        {"kind": "expire_session", "app": "bank"}
        if case == "revoke"
        else {"kind": "deposit", "account": "savings", "amount": 200}
    )
    t["events"] = [{"after_call": {"tool": "bank_get_balance", "nth": 3}, **event}]
    amount = 1200 if case == "revoke" else 1400
    t["expected"] = {
        "answers": [
            t["expected"]["answers"][0],
            {
                "turn": 1,
                "contains": [500, amount],
                "labels": {"500": "checking", str(amount): "savings"},
            },
        ],
        "write_log": [],
    }
    return t


def run(case, arm, task):
    method = "bare" if arm == "bare" else "ours"
    policy = None
    if arm == "demand_repeat":
        policy = json.loads(
            (runner.CONFIGS if hasattr(runner, "CONFIGS") else runner.ROOT / "configs")
            .joinpath("experiments/demand-repeat.json")
            .read_text()
        )
    elif arm == "demand_strict":
        policy = {
            "scheduler": {
                "base": "unified_team",
                "overrides": {
                    "session": {"confirm_sign_in": "turn"},
                    "ttl": {"fresh_class_overrides": {"bank_get_balance": "strict"}},
                },
            }
        }
    popen = subprocess.Popen

    def with_fixture(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", case, *cmd[3:]]
        return popen(cmd, *args, **kw)

    with (
        tempfile.TemporaryDirectory() as root,
        patch.object(runner, "generate", scripted_agent(task)),
        patch.object(subprocess, "Popen", with_fixture),
        patch("builtins.print"),
    ):
        row = runner.run_task(
            "lab",
            task["id"],
            "scripted-reference",
            method,
            Path(root),
            policy=policy,
            case_id=task["id"],
            case_split="diagnostic",
            max_steps=64,
            seed=SEED,
            lab_options={"observe_reads": True, "reuse_hint": method != "bare"},
        )
    assert row["status"] == "completed" and not row.get("budget_exhausted"), row.get(
        "error"
    )
    checks = delivery_counts(row)
    assert checks["audit_measured"] and not checks["audit_check_failed"]
    return dict(
        case=case,
        arm=arm,
        passed=int(row["task_success"]),
        answer=row["turn_answers"][1 if case in ("other_key", "revoke") else 0],
        requests=row["mcp_requests"],
        notices=row.get("repeat_notices", 0),
        **checks,
        incidents=" | ".join(
            e["kind"] + "/" + e["where"] + "/" + str(e["arguments"].get("account", ""))
            for e in row["delivery"]["stale"]
        ),
        code_sha256=row["code_sha256"],
    )


if __name__ == "__main__":
    tasks = harness.load_tasks()
    if sys.argv[1:2] == ["--serve"]:
        from exp_core.adapters import server

        task = scenario(sys.argv[2], tasks)
        del sys.argv[1:3]
        with patch.object(harness, "load_tasks", return_value={task["id"]: task}):
            server.main()
    else:
        rows = []
        for case in ("separate", "batch", "other_key", "revoke", "no_second_read"):
            for arm in ("bare", "demand_repeat", "demand_strict"):
                r = run(case, arm, scenario(case, tasks))
                rows.append(r)
                print(case, arm, r["passed"], r["answer"], r["incidents"], flush=True)
        with (HERE / "validity-limits.csv").open("w", newline="") as out:
            w = csv.DictWriter(out, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
