"""Compare reuse policies on 18 development tasks with a scripted agent.

No tools in these adapted environments are on the built-in lab's reviewed
public list. The m2_off fallback disables M2, retaining the other three modules.
"""

from compare_reuse import harness, measure, policy_for
from pathlib import Path
import json
import csv
import argparse

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=("original", "validated", "bare", "repeat", "m2_off"))
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    tasks = harness.load_tasks()
    policy = policy_for(args.arm)
    args.out_dir.mkdir(exist_ok=True, parents=True)
    cases = json.loads(Path("data/smoke-v6-cases.json").read_text())["cases"]
    with (args.out_dir / (args.arm + ".csv")).open("w", newline="") as f:
        for i, c in enumerate(cases):
            task = tasks[c["task_id"]]
            r = measure(args.arm, "smoke-v6", task["id"], task, policy)
            if not i:
                w = csv.DictWriter(f, fieldnames=list(r))
                w.writeheader()
            w.writerow(r)
            f.flush()
