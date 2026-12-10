"""What each store is worth on the combined family, on the reference solution.

The reference solution is a perfect agent: it asks for exactly what the gold
turns need, so this is the ceiling of what a store can save, not what a real
model gets (``docs/smoke-v2-report.md`` section 12 measured the gap). It is
cheap - no model calls - so it is the loop to iterate the case design in before
spending a live run.

One run per store per case, switching that store off and nothing else, so the
numbers are paired: every case contributes a delta against its own ``ours``
run.

usage: python -m scripts.combo_estimate [--cases data/tune-v3-cases.json]
                                        [--limit N] [--family combo]
"""
import argparse
import json
import statistics
import tempfile
from collections import defaultdict
from pathlib import Path
from unittest import mock

from exp_core import runner
from exp_core.lab.evaluation import SEED, script_budget
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent
from exp_core.settings import DATA

STORES = ("M1", "M2", "M3", "M4")
METRICS = ("mcp_requests", "logical_tool_calls")


def run(task_id, task, disabled=()):
    policy = {"scheduler": "unified_team"}
    if disabled:
        policy["disabled_modules"] = list(disabled)
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(runner, "generate", scripted_agent(task)), \
            mock.patch("builtins.print"):
        return runner.run_task("lab", task_id, "ref", "ours", Path(tmp),
                               max_steps=script_budget(task), policy=policy,
                               case_id=task_id, case_split="dev", seed=SEED)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DATA / "tune-v3-cases.json")
    parser.add_argument("--family", default="combo")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    tasks = load_tasks()
    wanted = [c["task_id"] for c in json.loads(args.cases.read_text())["cases"]
              if c["scenario"] == args.family]
    wanted = wanted[:args.limit] if args.limit else wanted
    deltas, hits, totals = defaultdict(list), defaultdict(list), defaultdict(int)
    print(f"{len(wanted)} 例 {args.family}（{args.cases.name}）")
    for task_id in wanted:
        task = tasks[task_id]
        base = run(task_id, task)
        totals["ours"] += base["mcp_requests"]
        for store in STORES:
            row = run(task_id, task, [store])
            totals[store] += row["mcp_requests"]
            deltas[store].append((row["mcp_requests"] - base["mcp_requests"])
                                 / max(1, base["mcp_requests"]) * 100)
            hits[store].append((base.get(store) or {}).get("cache_hits", 0))
    print(f"\n{'存储':<6}{'关掉后请求数':>12}{'相对 ours':>11}{'每例中位':>10}{'≥1 的例数':>11}")
    for store in STORES:
        share = (totals[store] - totals["ours"]) / totals["ours"] * 100
        gained = sum(1 for d in deltas[store] if d > 0)
        print(f"{store:<6}{totals[store]:>12}{share:>+10.1f}%"
              f"{statistics.median(deltas[store]):>+9.1f}%{gained:>8}/{len(wanted)}")
    print(f"\nours 合计请求数 {totals['ours']}，每例 {totals['ours']/len(wanted):.1f}")


if __name__ == "__main__":
    main()
