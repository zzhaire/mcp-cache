"""Preflight the frozen experiments. Live inference requires an explicit --run directory."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from runtime import (
    ABLATION,
    LOCK,
    MAIN,
    ROOT,
    check,
    digest,
    policy,
    prepare,
    tasks,
    variant,
)

GROUPS = {
    "main": MAIN,
    "ablation": ABLATION,
    "stress": ("B0", "Ours"),
    "stability": ("B0", "Ours"),
}


def live(runner, args, cases, version, method, config):
    from exp_core.settings import MODEL_BACKEND, MODEL_CLI

    adapter = ROOT / "runtime/scripts/flash_c1.py"
    check(
        MODEL_BACKEND == "traex" and Path(MODEL_CLI).resolve() == adapter,
        "Configure the C1 adapter as described in docs/rerun.md",
    )
    suite = LOCK["suites"][args.suite]
    options = dict(audit=True, observe_reads=True, reuse_hint=args.arm in MAIN[1:-1])
    protocol = dict(
        model=LOCK["model"],
        params=LOCK["params"],
        options=options,
        arm=args.arm,
        code=LOCK["code"][version],
        suite=suite["sha256"],
        policy=LOCK["policy"][args.arm],
        adapter=digest(adapter),
        opencode=digest(adapter.with_name("flash_opencode.py")),
    )
    payload = json.dumps(protocol, sort_keys=True).encode()
    args.run.mkdir(parents=True, exist_ok=False)
    (args.run / "protocol.json").write_bytes(payload)
    for case in cases[: args.limit]:
        task = case["task_id"]
        folder = args.run / task
        folder.mkdir()
        row = runner.run_task(
            "lab",
            task,
            LOCK["model"],
            method,
            folder,
            policy=config,
            case_id=task,
            case_split=case["split"],
            scenario=case["scenario"],
            lab_options=options.copy(),
            task_sha256=suite["tasks"][task],
            suite_sha256=suite["sha256"],
            run_config_sha256=hashlib.sha256(payload).hexdigest(),
            **LOCK["params"],
        )
        print(task, args.arm, row["status"], flush=True)
        if row["status"] != "completed" or row.get("usage_unknown_attempts"):
            raise SystemExit(f"Incomplete run. Inspect {folder}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=GROUPS)
    parser.add_argument("--arm", help="One method. Defaults to all for validation.")
    parser.add_argument("--data", type=Path, default=ROOT / "runtime/data")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--code-only", action="store_true", help="Skip external tasks")
    mode.add_argument(
        "--run", type=Path, help="Enable paid calls and write to a new directory"
    )
    parser.add_argument("--limit", type=int, help="First N cases for a paid run")
    args = parser.parse_args()
    if args.limit is not None and (not args.run or args.limit < 1):
        parser.error("--limit requires --run and a positive count")
    if args.run and not args.arm:
        parser.error("Choose one --arm for paid runs")
    if args.arm is None:
        for name in GROUPS[args.suite]:
            subprocess.run(
                [sys.executable, __file__, *sys.argv[1:], "--arm", name], check=True
            )
        return
    if args.arm not in GROUPS[args.suite]:
        parser.error(f"Choose from {GROUPS[args.suite]}")
    if args.run:
        args.run = args.run.resolve()
        os.environ["MCP_EXPERIMENT_ENV"] = str(
            Path(
                os.environ.get(
                    "MCP_EXPERIMENT_ENV",
                    ROOT / "runtime/configs/environment.local.json",
                )
            ).resolve()
        )
    else:
        os.environ["MCP_EXPERIMENT_ENV"] = os.devnull
    version = variant(args.suite, args.arm)
    with tempfile.TemporaryDirectory() as tmp:
        runner = prepare(
            tmp,
            version,
            None if args.code_only or args.suite == "stress" else args.data.resolve(),
        )
        method, config = policy(runner, args.arm)
        cases = [] if args.code_only else tasks(args.suite)
        print(
            args.suite,
            args.arm,
            "code, policy and vectors verified.",
            len(cases),
            "tasks checked",
        )
        if args.run:
            if args.limit and args.limit > len(cases):
                parser.error("--limit exceeds the suite size")
            live(runner, args, cases, version, method, config)


if __name__ == "__main__":
    main()
