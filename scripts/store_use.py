"""Which of M1-M4 a case set actually puts to work.

For every case of a set, replay the reference calls through the **complete
runner** (publication and turn-start renewal included, as
``exp_core.lab.evaluation.measure_reference`` does) with the frozen method, and
again with one store switched off. What changes is the store's contribution on
that set.

The earlier version of this script used ``exp_core.lab.harness.run_gold``, the
access-stack replay, which does not run the turn-start renewals or the
publication channel; it therefore understated M2, whose saving arrives through
exactly those. ``--path replay`` still selects it, for comparison.

usage: python scripts/store_use.py [--set main] [--limit N] [--workers 8]
                                   [--path runner|replay]
"""
import argparse
import copy
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core import runner  # noqa: E402
from exp_core.lab.evaluation import measure_reference  # noqa: E402
from exp_core.lab.harness import load_tasks, run_gold  # noqa: E402

SEED = 20261116
SCHEDULER = "unified_team"
ARMS = {
    "ours": (),
    "ours_no_m1": ("M1",),
    "ours_no_m2": ("M2",),
    "ours_no_m3": ("M3",),
    "ours_no_m4": ("M4",),
}


def _policy(disabled):
    policy = {"scheduler": SCHEDULER}
    if disabled:
        policy["disabled_modules"] = disabled
    return policy


def job(args):
    """One (case, arm) measurement: requests, tool calls and what went wrong."""
    task_id, label, path = args
    disabled = ARMS[label]
    try:
        if path == "runner":
            # The complete runner, with publication and turn-start renewal.
            row = measure_reference_with(task_id, _policy(disabled))
            return {"task": task_id, "arm": label, "requests": row["requests"],
                    "calls": row["calls"], "ok": row["ok"],
                    "verdict": row["verdict"], "stale": row["stale_values"],
                    "error": row["error"]}
        run = run_gold(copy.deepcopy(load_tasks()[task_id]),
                       runner.resolve_policy("ours", _policy(disabled)), seed=SEED)
        return {"task": task_id, "arm": label, "requests": run["requests"],
                "calls": run["logical_calls"], "ok": True,
                "verdict": run["oracle"]["overlay"]["verdict"],
                "stale": run["delivery"]["stale"] + run["delivery"]["stale_references"],
                "error": None}
    except Exception as error:  # noqa: BLE001
        return {"task": task_id, "arm": label, "error": repr(error)[:200]}


def measure_reference_with(task_id, policy):
    """``measure_reference`` for a policy that switches a store off.

    It takes a scheduler preset, not a policy, so the run is made here the
    same way, with that module's own budget, agent and counters.
    """
    import tempfile
    from unittest import mock

    from exp_core.lab.evaluation import (SEED as EVAL_SEED, delivery_counts,
                                         execution_counts, script_budget)
    from exp_core.lab.selfcheck import scripted_agent

    task = load_tasks()[task_id]
    with tempfile.TemporaryDirectory() as temp, \
            mock.patch.object(runner, "generate", scripted_agent(task)), \
            mock.patch("builtins.print"):
        row = runner.run_task("lab", task_id, "scripted-reference", "ours", Path(temp),
                              max_steps=script_budget(task), policy=policy,
                              case_id=task_id, case_split="diagnostic", seed=EVAL_SEED,
                              lab_options={"audit": True})
    overlay = (row.get("oracle") or {}).get("overlay") or {}
    counts = execution_counts(row)
    return {"requests": row.get("mcp_requests"),
            "calls": row.get("logical_tool_calls"),
            "verdict": overlay.get("verdict"), **counts,
            **delivery_counts(row)}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", default="main")
    parser.add_argument("--limit", type=int, default=24)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--path", choices=["runner", "replay"], default="runner")
    args = parser.parse_args(argv)
    cases = json.loads((ROOT / "data" / f"{args.set}-cases.json").read_text())["cases"]
    cases = cases[: args.limit]
    family = {c["task_id"]: c["scenario"] for c in cases}
    ids = [c["task_id"] for c in cases]
    jobs = [(i, a, args.path) for i in ids for a in ARMS]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(job, jobs, chunksize=2))
    errors = [r for r in rows if r.get("error")]
    total = defaultdict(lambda: defaultdict(int))
    per_family = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    for r in rows:
        if r.get("error"):
            continue
        for cell in (total[r["arm"]], per_family[family[r["task"]]][r["arm"]]):
            cell["cases"] += 1
            cell["requests"] += r["requests"] or 0
            cell["calls"] += r["calls"] or 0
            cell["fail"] += r["verdict"] != "pass"
            cell["stale"] += r["stale"] or 0

    def show(label, table, base):
        cell = table[label]
        if not cell["cases"]:
            return f"  {label:12s} no runs"
        ratio = lambda key: (f"{cell[key] / base[key] - 1:+.1%}"  # noqa: E731
                             if base.get(key) else "-")
        return (f"  {label:12s} cases {cell['cases']:3d}  requests {cell['requests']:5d} "
                f"({ratio('requests')})  tool calls {cell['calls']:5d} "
                f"({ratio('calls')})  verdict-fail {cell['fail']:3d}  "
                f"stale {cell['stale']:3d}")

    print(f"{args.set}: {len(ids)} cases, path {args.path}, errors {len(errors)}")
    for label in ARMS:
        print(show(label, total, total["ours"]))
    for fam in sorted(per_family):
        print(f"== {fam}")
        for label in ARMS:
            print(show(label, per_family[fam], per_family[fam]["ours"]))
    for e in errors[:5]:
        print("  error:", e["task"], e["arm"], e["error"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
