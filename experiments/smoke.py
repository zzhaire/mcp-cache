"""Exercise one reference trajectory per benchmark without launching a model."""

import argparse
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from runtime import LOCK, ROOT, check, policy, prepare, tasks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "runtime/data")
    args = parser.parse_args()
    os.environ["MCP_EXPERIMENT_ENV"] = str(
        Path(
            os.environ.get(
                "MCP_EXPERIMENT_ENV", ROOT / "runtime/configs/environment.local.json"
            )
        ).resolve()
    )
    with tempfile.TemporaryDirectory() as tmp:
        runner = prepare(tmp, "baseline", args.data.resolve())
        cases = tasks("main")
        method, config = policy(runner, "B0")
        from exp_core.lab.selfcheck import scripted_agent
        from exp_core.matrix import load_task_table

        table = load_task_table(datasets={"lab"})["lab"]
        for dataset in ("bfcl", "tau2", "appworld"):
            case = next(c for c in cases if c["source_dataset"] == dataset)
            task = case["task_id"]
            out = Path(tmp) / task
            out.mkdir()
            with patch.object(runner, "generate", scripted_agent(table[task])):
                row = runner.run_task(
                    "lab",
                    task,
                    "scripted-reference",
                    method,
                    out,
                    policy=config,
                    case_id=task,
                    case_split=case["split"],
                    scenario=case["scenario"],
                    lab_options=dict(audit=True, observe_reads=True, reuse_hint=False),
                    task_sha256=LOCK["suites"]["main"]["tasks"][task],
                    suite_sha256=LOCK["suites"]["main"]["sha256"],
                    **LOCK["params"],
                )
            check(
                row["status"] == "completed"
                and row["model_calls"] == 0
                and row["task_success"],
                row.get("traceback") or f"Reference run failed: {task}",
            )


if __name__ == "__main__":
    main()
