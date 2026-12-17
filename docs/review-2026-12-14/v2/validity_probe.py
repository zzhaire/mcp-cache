"""Replay the validity policies with a scripted agent. No model calls.

From experiments run .venv/bin/python docs/review-2026-12-14/v2/validity_probe.py
with an arm name. Each invocation writes the chosen arm to a separate CSV.
"""

import csv
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from exp_core import runner
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent
from exp_core.lab.evaluation import SEED, script_budget, delivery_counts


def measure(name, task):
    method = "bare" if name == "bare" else "ours"
    confirm = name.split("_")[0]
    mode = dict(ours="never", ahead="turn_ahead", demand="turn", bare="never")[confirm]
    spec = {"base": "unified_team", "overrides": {"session": {"confirm_sign_in": mode}}}
    if name.endswith("_strict"):
        spec["overrides"]["ttl"] = {
            "fresh_class_overrides": {"bank_get_balance": "strict"}
        }
    policy = {"scheduler": spec} if method == "ours" else None
    if name in {"demand_recheck", "demand_repeat"}:
        policy = json.loads(
            (
                Path("configs/experiments") / (name.replace("_", "-") + ".json")
            ).read_text()
        )
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(runner, "generate", scripted_agent(task)),
        patch("builtins.print"),
    ):
        r = runner.run_task(
            "lab",
            task["id"],
            "scripted-reference",
            method,
            Path(temp),
            max_steps=script_budget(task),
            policy=policy,
            case_id=task["id"],
            case_split="diagnostic",
            seed=SEED,
            lab_options={"audit": True, "reuse_hint": method != "bare"},
        )
    assert r["status"] == "completed" and not r.get("budget_exhausted"), r.get("error")
    return dict(
        arm=name,
        task=task["id"],
        requests=r["mcp_requests"],
        passed=int(r["task_success"]),
        oracle=r["oracle"]["verdict"],
        **delivery_counts(r),
        policy_sha256=r.get("scheduler_policy_sha256"),
        code_sha256=r["code_sha256"],
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "arm",
        choices=(
            "bare",
            "ours",
            "ahead",
            "demand",
            "ahead_strict",
            "demand_strict",
            "demand_recheck",
            "demand_repeat",
        ),
    )
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).parent)
    parser.add_argument("--suite", choices=("stress", "basic"), default="stress")
    args = parser.parse_args()
    name = args.arm
    tasks = load_tasks()
    manifest = "lab-stress-cases.json" if args.suite == "stress" else "lab-cases.json"
    cases = json.loads((Path("data") / manifest).read_text())["cases"]
    args.out_dir.mkdir(parents=True, exist_ok=True)
    prefix = "basic-" if args.suite == "basic" else ""
    with open(args.out_dir / (prefix + name + ".csv"), "w", newline="") as f:
        for i, c in enumerate(cases):
            data = measure(name, tasks[c["task_id"]])
            if not i:
                w = csv.DictWriter(f, fieldnames=list(data))
                w.writeheader()
            w.writerow(data)
            f.flush()
