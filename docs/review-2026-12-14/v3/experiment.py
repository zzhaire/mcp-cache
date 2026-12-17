"""Fixed-script controlled local trials. No held-out or model access."""

import argparse
import csv
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v2"))
import compare_reuse as comp
from exp_core.lab.selfcheck import scripted_agent


def agent(t):
    if not t.get("parallel"):
        return scripted_agent(t)
    # Match the host's interleaving: one decision per active turn per round.
    groups = {g[0]: g for g in t["parallel"]}
    active, next_turn = [], 0

    def decide(*args, **kwargs):
        nonlocal next_turn
        if not active:
            group = groups.get(next_turn, [next_turn])
            for i in group:
                active.append((i, scripted_agent({**t, "gold": [t["gold"][i]]})))
            next_turn = group[-1] + 1
        i, script = active.pop(0)
        response, usage = script(*args, **kwargs)
        if not response["done"]:
            active.append((i, script))
        return response, usage

    return decide


def cases(part):
    tasks = comp.harness.load_tasks()
    if part == "checks":
        for key in comp.PROBES:
            yield "probe", key, comp.scenario(key, tasks)
    suites = {
        "checks": ["lab-stress", "lab"],
        "transfer": ["smoke-v6"],
        "extra": ["lab-par", "lab-long", "lab-session", "lab-gain", "lab-team-dev"],
    }
    for suite in suites[part]:
        for case in json.loads(Path(f"data/{suite}-cases.json").read_text())["cases"]:
            task = tasks[case["task_id"]]
            yield suite, task["id"], task


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("part", choices=["checks", "transfer", "extra"])
    p.add_argument("arm", choices=("bare", "original", "validated", "revision"))
    p.add_argument("out", type=Path)
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    policy = comp.policy_for(args.arm)
    with (
        patch.object(comp, "scripted_agent", agent),
        (args.out / f"{args.part}-{args.arm}.csv").open("w") as f,
    ):
        for i, (suite, case, task) in enumerate(cases(args.part)):
            r = comp.measure(args.arm, suite, case, task, policy)
            if not i:
                writer = csv.DictWriter(f, fieldnames=list(r), lineterminator="\n")
                writer.writeheader()
            writer.writerow(r)
            f.flush()
            if not r["passed"]:
                print(args.arm, case, r["failures"], r["incidents"], flush=True)
