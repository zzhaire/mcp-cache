"""Small, explicit Claude CLI diagnostic. No retries of completed tasks."""

import argparse
import csv
import json
import os
from pathlib import Path
import sys
from experiment import comp
from exp_core.settings import MODEL_BACKEND, MODEL_CLI
from exp_core.lab.evaluation import delivery_counts, provenance
from exp_core import runner

CASES = (
    "lab-contract-drift",
    "time-midturn-contract-drift",
    "lab-repeat-read",
    "lab-write-overlap",
    "m3-session-churn",
    "m2-contract-drift-repeated",
    "m2-read-storm",
)  # last case is a separate load check
ARMS = ("original", "revision", "bare")


def run(root, arm, i):
    if MODEL_BACKEND != "claude" or Path(MODEL_CLI).name != "claude":
        raise RuntimeError("use MCP_MODEL_BACKEND=claude and local Claude CLI")
    if os.environ.get("ANTHROPIC_BASE_URL") or os.environ.get("MCP_TRACE_CONTEXT"):
        raise RuntimeError("use local subscription and redacted traces")
    case = CASES[i]
    folder = root / case / arm
    folder.mkdir(parents=True, exist_ok=False)
    config = json.loads(Path("configs/smoke-v6.json").read_text())
    task = comp.harness.load_tasks()[case]
    row = runner.run_task(
        "lab",
        case,
        config["model"],
        "bare" if arm == "bare" else "ours",
        folder,
        case_id=case,
        policy=comp.policy_for(arm),
        case_split="dev",
        max_steps=config["max_steps"],
        delay_ms=config["delay_ms"],
        jitter_ms=config["jitter_ms"],
        seed=config["seed"],
        task_sha256=provenance({}, task)["task_sha256"],
        lab_options={
            "audit": True,
            "observe_reads": True,
            "reuse_hint": arm != "bare",
            "repair_cli_arguments": True,
        },
    )
    if row["status"] != "completed":
        raise RuntimeError(row.get("error"))
    if row.get("budget_exhausted") or row.get("prompt_tokens") is None:
        raise RuntimeError("incomplete trajectory")
    if (
        row["prompt_tokens"] > 350000
        or delivery_counts(row)["audit_check_failed"]
        or (arm == "revision" and row["delivery"]["stale"])
    ):
        raise RuntimeError("pause the pilot to inspect budget or audit")


def export(root, output):
    rows = []
    for idx, case in enumerate(CASES):
        for arm in ARMS:
            for p in (root / case / arm).glob("*.result.json"):
                r = json.loads(p.read_text())
                reports = [
                    json.loads(line)
                    for line in p.with_suffix("")
                    .with_suffix(".jsonl")
                    .read_text()
                    .splitlines()
                ]
                resolved = {
                    e.get("model")
                    for m in reports
                    for e in m.get("raw_events", [])
                    if e.get("type") == "system" and e.get("subtype") == "init"
                }
                rows.append(
                    dict(
                        case=case,
                        arm=arm,
                        requested=r["model"],
                        resolved="|".join(sorted(filter(None, resolved))),
                        status=r["status"],
                        passed=r["task_success"],
                        oracle=r.get("oracle", {}).get("verdict"),
                        needs_review=(r.get("score") or {}).get("review"),
                        wrong_write=(r.get("score") or {}).get("wrong_write"),
                        cli_turns=sum(
                            e.get("num_turns", 0)
                            for m in reports
                            for e in m.get("raw_events", [])
                            if e.get("type") == "result"
                        ),
                        calls=r["model_calls"],
                        requests=r["mcp_requests"],
                        input=r["prompt_tokens"],
                        output=r["output_tokens"],
                        cached=r["cached_input_tokens"],
                        retries=r["model_retries"],
                        truncated=r.get("budget_exhausted", False),
                        **delivery_counts(r),
                        batches=r.get("change_notifications", 0),
                        checks=r.get("revision_checks", 0),
                        reminders=r.get("evidence_notices", 0),
                        m2_hits=r["runtime"]["M2_hits"],
                        failures="|".join(
                            c["check"]
                            for c in r.get("oracle", {}).get("checks", [])
                            if not c["ok"]
                        ),
                        run=r["run_id"],
                        code_sha256=r["code_sha256"],
                        policy_sha256=r["policy_sha256"],
                    )
                )
    with output.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--arm", choices=ARMS)
    p.add_argument("--case", type=int, choices=range(len(CASES)))
    p.add_argument("--export", type=Path)
    a = p.parse_args()
    if a.export:
        export(a.root, a.export)
    elif a.arm and a.case is not None:
        run(a.root, a.arm, a.case)
    else:
        p.error("select one --arm and --case, or --export")
