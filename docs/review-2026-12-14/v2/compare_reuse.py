"""Scripted built-in lab comparison. Only validated uses the server change feed.

From experiments, run .venv/bin/python docs/review-2026-12-14/v2/compare_reuse.py
with one arm and --out-dir. No training, model calls or changes to defaults.
"""

import argparse
import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from validity_limits import HERE, scenario as original
from exp_core import runner
from exp_core.lab import harness
from exp_core.lab.domains import make_world
from exp_core.lab.evaluation import SEED, delivery_counts, script_budget
from exp_core.lab.selfcheck import scripted_agent
from exp_core.lab.world import TOOLS, LATER_TOOLS

ARMS = (
    "original",
    "validated",
    "revision",
    "bare",
    "repeat",
    "balance",
    "balance_lazy",
    "static_lazy",
    "public_lazy",
    "m2_off",
)
PROBES = (
    "separate",
    "batch",
    "other_key",
    "revoke",
    "static_revoke",
    "transfer_log",
    "no_second_read",
)


def policy_for(arm):
    if arm == "original":
        return {"scheduler": {"base": "unified_team"}}
    if arm == "revision":
        return json.loads(Path("configs/experiments/revision-reuse.json").read_text())
    if arm == "validated":
        return json.loads(Path("configs/experiments/validated-reuse.json").read_text())
    if arm == "bare":
        return None
    overrides = {"session": {"confirm_sign_in": "turn"}}
    if arm == "repeat":
        overrides["ttl"] = {"refresh_in_turn": "always"}
    if arm in ("balance", "balance_lazy"):
        overrides["ttl"] = {"fresh_class_overrides": {"bank_get_balance": "strict"}}
    if arm.endswith("_lazy") or arm == "m2_off":
        overrides["prefetch"] = {"enabled": False}
    if arm in ("static_lazy", "public_lazy"):
        # Only the built-in lab. A runtime assertion below rejects unrecognized
        # mutable or protected tools absent from this fixed contract.
        bypass = {
            name: "strict"
            for name, s in {**TOOLS, **LATER_TOOLS}.items()
            if s["kind"] == "read"
            and (
                s.get("fresh_class") != "static"
                or (arm == "public_lazy" and s.get("auth") is not False)
            )
        }
        overrides["ttl"] = {"fresh_class_overrides": bypass}
    policy = {"scheduler": {"base": "unified_team", "overrides": overrides}}
    if arm == "m2_off":
        policy["disabled_modules"] = ["M2"]
    return policy


def scenario(case, tasks):
    if case not in ("static_revoke", "transfer_log"):
        return original(case, tasks)
    t = original("other_key", tasks)
    login = t["gold"][0]["steps"][0]
    if case == "static_revoke":
        login[0]["arguments"]["app"] = "shop"
        t["turns"] = [
            "Sign in to the shop as alice with password pw-alice. What is the name of sku-lamp?",
            "Look up sku-pen, then give the name of sku-lamp.",
        ]

        def item(sku, key):
            return [
                {"name": "shop_get_item", "arguments": {"sku": "sku-" + sku}, "as": key}
            ]

        t["gold"] = [
            {"steps": [login, item("lamp", "a")], "answer": "{a[name]}"},
            {
                "steps": [item("pen", "b"), item("lamp", "a")],
                "answer": "{b[name]}, {a[name]}",
            },
        ]
        t["events"] = [
            {
                "after_call": {"tool": "shop_get_item", "nth": 2},
                "kind": "expire_session",
                "app": "shop",
            }
        ]
        wants = [["Lamp"], ["Pen", "Lamp"]]
    else:
        t["turns"] = [
            "Sign in to the bank as alice with password pw-alice. List transfers for savings.",
            "Read checking, then list transfers for savings.",
        ]
        history = [
            {
                "name": "bank_list_transfers",
                "arguments": {"account": "savings"},
                "as": "log",
            }
        ]
        t["gold"] = [
            {"steps": [login, history], "answer": "{log}"},
            {"steps": [t["gold"][1]["steps"][0], history], "answer": "{log}"},
        ]
        t["events"][0]["after_call"]["nth"] = 1
        wants = [["[]"], ["ext-1", 200]]
    t["expected"] = {
        "write_log": [],
        "answers": [dict(turn=i, contains=values) for i, values in enumerate(wants)],
    }
    return t


def measure(arm, suite, case, t, policy):
    if arm in ("static_lazy", "public_lazy"):
        bypass = policy["scheduler"]["overrides"]["ttl"]["fresh_class_overrides"]
        for name, s in make_world(t).contract().items():
            if s["kind"] == "read" and name not in bypass:
                assert s.get("fresh_class") == "static" and (
                    arm == "static_lazy" or s["principal"] is None
                ), name
    popen = subprocess.Popen

    def with_fixture(cmd, *args, **kw):
        if suite == "probe" and cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", case, *cmd[3:]]
        return popen(cmd, *args, **kw)

    with (
        tempfile.TemporaryDirectory() as root,
        patch.object(runner, "generate", scripted_agent(t)),
        patch.object(subprocess, "Popen", with_fixture),
        patch("builtins.print"),
    ):
        row = runner.run_task(
            "lab",
            t["id"],
            "scripted-reference",
            "bare" if arm == "bare" else "ours",
            Path(root),
            policy=policy,
            case_id=t["id"],
            case_split="diagnostic",
            max_steps=64 if suite == "probe" else script_budget(t),
            seed=SEED,
            lab_options={
                "audit": True,
                "observe_reads": True,
                "reuse_hint": arm != "bare",
            },
        )
    assert row["status"] == "completed" and not row.get("budget_exhausted"), row.get(
        "error"
    )
    checks = delivery_counts(row)
    assert checks["audit_measured"] and not checks["audit_check_failed"]
    return dict(
        suite=suite,
        case=case,
        arm=arm,
        passed=int(row["task_success"]),
        requests=row["mcp_requests"],
        catalog=row["mcp_requests_catalog"],
        prefetch=row["prefetch_requests"],
        m2_hits=row["runtime"]["M2_hits"],
        m1_hits=row["runtime"]["M1_hits"],
        m3_hits=row["runtime"]["M3_hits"],
        m4_hits=row["runtime"]["M4_hits"],
        published=row["publish_results_count"],
        notifications=row.get("change_notifications", 0),
        notification_bytes=row.get("change_bytes", 0),
        header_checks=row.get("revision_checks", 0),
        header_bytes=row.get("revision_header_bytes_read", 0),
        resets=row.get("revision_resets", 0),
        reminders=row.get("evidence_notices", 0),
        publish_bytes=row.get("publish_bytes", 0),
        body_bytes=row["request_body_bytes"] + row["response_body_bytes"],
        **checks,
        failures="|".join(c["check"] for c in row["oracle"]["checks"] if not c["ok"]),
        incidents="|".join(
            e["kind"] + "/" + e["where"] + "/" + e["tool"]
            for e in row["delivery"]["stale"]
        ),
        policy_sha256=row.get("scheduler_policy_sha256"),
        code_sha256=row["code_sha256"],
    )


def main():
    tasks = harness.load_tasks()
    if sys.argv[1:2] == ["--serve"]:
        from exp_core.adapters import server

        task = scenario(sys.argv[2], tasks)
        del sys.argv[1:3]
        with patch.object(harness, "load_tasks", return_value={task["id"]: task}):
            server.main()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=ARMS)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    out = args.out_dir
    out.mkdir(exist_ok=True, parents=True)
    policy = policy_for(args.arm)
    if policy:
        (out / (args.arm + ".json")).write_text(json.dumps(policy, indent=2) + "\n")
    cases = [("probe", k, scenario(k, tasks)) for k in PROBES]
    for suite, file in [
        ("stress", "lab-stress-cases.json"),
        ("basic", "lab-cases.json"),
    ]:
        cases.extend(
            (suite, c["task_id"], tasks[c["task_id"]])
            for c in json.loads((Path("data") / file).read_text())["cases"]
        )
    with (out / (args.arm + ".csv")).open("w", newline="") as f:
        for i, (suite, case, task) in enumerate(cases):
            r = measure(args.arm, suite, case, task, policy)
            if i == 0:
                w = csv.DictWriter(f, fieldnames=list(r))
                w.writeheader()
            w.writerow(r)
            f.flush()
            if not r["passed"]:
                print(args.arm, case, r["incidents"], r["failures"], flush=True)


if __name__ == "__main__":
    main()
