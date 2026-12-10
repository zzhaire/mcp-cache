"""Does each store get a chance to work, and does the real model take it? (2026-12-09)

The live M1-M4 ablation measures almost nothing outside M2
(``docs/smoke-v2-report.md`` section 11). Two very different things would
explain that, and they need different fixes:

* the **case set** gives a store nothing to reuse -- then the diagonal is
  small because the mechanism never fires, however good the algorithm is;
* the **real model** does not walk the path the case lays out -- then the
  opportunity is there and goes unused, which is about the model (or about how
  the method offers the reuse), not about the data.

So measure both. The reference solution replayed through the complete runner
is the opportunity: a perfect agent on this case, same stores, same
publication. The live run is what haiku actually did. Printing them side by
side separates the two explanations per store and per family.

usage: python scripts/store_opportunity.py [--set smoke-v2] [--runs results/smoke-v3-exp1]
                                           [--workers 8]
"""
import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

STORES = ("M1", "M3", "M4")


def hits_of(row):
    """``{store: hits}`` from one result row, live or replayed.

    M2 keeps no per-run dict of its own; its reuse shows up as reads the host
    answered without a request, so it is reported as a blank rather than a
    wrong zero.
    """
    out = {}
    m1 = row.get("M1") or {}
    out["M1"] = m1.get("cache_hits", 0)
    out["M1_fetches"] = m1.get("directory_fetches", 0)
    out["M3"] = (row.get("M3") or {}).get("cache_hits", 0)
    operations = (row.get("M4") or {}).get("operations") or []
    # An M4 hit is an operation the store answered again rather than resending.
    out["M4"] = sum(max(0, (operation.get("attempts") or 1) - 1)
                    for operation in operations)
    out["M4_operations"] = len(operations)
    out["requests"] = row.get("mcp_requests") or 0
    out["calls"] = row.get("logical_tool_calls") or 0
    return out


def reference(task_id):
    """Replay the reference solution through the whole runner, frozen method."""
    import tempfile
    from unittest import mock

    from exp_core import runner
    from exp_core.lab.evaluation import SEED as EVAL_SEED, script_budget
    from exp_core.lab.harness import load_tasks
    from exp_core.lab.selfcheck import scripted_agent

    task = load_tasks()[task_id]
    with tempfile.TemporaryDirectory() as temp, \
            mock.patch.object(runner, "generate", scripted_agent(task)), \
            mock.patch("builtins.print"):
        row = runner.run_task("lab", task_id, "scripted-reference", "ours",
                              Path(temp), max_steps=script_budget(task),
                              policy={"scheduler": "unified_team"},
                              case_id=task_id, case_split="diagnostic",
                              seed=EVAL_SEED)
    return {"task": task_id, **hits_of(row),
            "turns": len(task["turns"]), "family": task.get("family")}


def live(root, method="ours"):
    """``{task: {store: mean hits}}`` from a real run's results."""
    rows = defaultdict(list)
    for path in sorted(root.glob("**/*.result.json")):
        row = json.loads(path.read_text(encoding="utf-8"))
        if row.get("dataset") != "lab" or row.get("status") != "completed":
            continue
        if row.get("method") != method:
            continue
        rows[row["task_id"]].append(hits_of(row))
    out = {}
    for task, runs in rows.items():
        out[task] = {key: sum(run[key] for run in runs) / len(runs)
                     for key in runs[0]}
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", default="smoke-v2")
    parser.add_argument("--runs", default="results/smoke-v3-exp1")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out")
    args = parser.parse_args()

    cases = json.loads((ROOT / "data" / f"{args.set}-cases.json").read_text(
        encoding="utf-8"))
    cases = cases["cases"] if isinstance(cases, dict) else cases
    task_ids = [case["task_id"] for case in cases]
    actual = live(ROOT / args.runs)

    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        ideal = {row["task"]: row for row in pool.map(reference, task_ids)}

    families = defaultdict(lambda: defaultdict(float))
    for task_id in task_ids:
        want, got = ideal.get(task_id), actual.get(task_id)
        if not want or not got:
            continue
        family = families[want["family"]]
        family["n"] += 1
        family["turns"] += want["turns"]
        for key in ("M1", "M1_fetches", "M3", "M4", "M4_operations",
                    "requests", "calls"):
            family[f"ideal_{key}"] += want[key]
            family[f"live_{key}"] += got[key]

    lines = [f"# 每块存储有没有机会、真实模型用没用上（{args.set}）", "",
             "**参考解**是同一个 case 用完整 runner 回放参考解（完美智能体，同样的存储和",
             "发布通道）——这是这套 case 给出的**机会上限**。**实测**是 haiku 真跑的结果。",
             "两者的差距区分开两种解释：机会本来就少（case 构造），还是有机会没用上（模型）。",
             "",
             "| 族 | 例数 | 轮/例 | 存储 | 参考解命中/例 | 实测命中/例 | 用上比例 |",
             "|---|---:|---:|---|---:|---:|---:|"]
    for name in sorted(families, key=lambda key: -families[key]["n"]):
        family = families[name]
        n = family["n"]
        for store in STORES:
            want = family[f"ideal_{store}"] / n
            got = family[f"live_{store}"] / n
            share = "—" if want == 0 else f"{got / want * 100:.0f}%"
            lines.append(f"| {name} | {n:.0f} | {family['turns'] / n:.1f} | "
                         f"{store} | {want:.1f} | {got:.1f} | {share} |")

    lines += ["", "## 请求数和工具调用数", "",
              "| 族 | 参考解 请求/例 | 实测 请求/例 | 参考解 调用/例 | 实测 调用/例 |",
              "|---|---:|---:|---:|---:|"]
    for name in sorted(families, key=lambda key: -families[key]["n"]):
        family = families[name]
        n = family["n"]
        lines.append(f"| {name} | {family['ideal_requests'] / n:.1f} | "
                     f"{family['live_requests'] / n:.1f} | "
                     f"{family['ideal_calls'] / n:.1f} | "
                     f"{family['live_calls'] / n:.1f} |")

    text = "\n".join(lines) + "\n"
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
