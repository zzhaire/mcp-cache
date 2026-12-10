"""Fixed-decision diagnostics. Run with .venv/bin/python scripts/borrow_probe.py."""

from collections import Counter, defaultdict
from contextlib import ExitStack
import argparse
import json
from time import perf_counter_ns
from unittest.mock import patch
import borrow_pilot as pilot
from borrow_pilot import harness, pub, runner, OUT, ROOT, Selector, degrade_contract

TASKS = harness.load_tasks()
core = [t["id"] for t in json.loads((ROOT / "data/lab-tasks.json").read_text())]
team = [
    c["task_id"]
    for c in json.loads((ROOT / "data/lab-team-dev-cases.json").read_text())["cases"]
]
POLICY = runner.resolve_policy("ours", {"scheduler": "unified_team"})


def calibration():
    # A no-cache developer calibration trace. Count changes only on repeat
    # observations of the same (tool,args) within the same simulated task.
    counts = defaultdict(Counter)
    for name in core[:10]:
        previous = {}
        raw = harness.run_gold(TASKS[name], runner.resolve_policy("bare"))
        for turn in raw["served"]:
            for call in turn:
                if call["error"]:
                    continue
                tool = call["name"]
                if tool not in pilot.PLAN or pilot.PLAN[tool]["kind"] != "read":
                    continue
                key = (tool, json.dumps(call["arguments"], sort_keys=True))
                value = call["text"]
                counts[tool]["reads"] += 1
                if key in previous:
                    counts[tool]["repeat"] += 1
                    counts[tool]["changed"] += previous[key] != value
                previous[key] = value
    return counts


def partial_contract(truth, level, source):
    predicted = pilot.inferred(truth, level)
    manual = degrade_contract(truth, "full")
    for name, spec in predicted.items():
        if source in ("coarse", "fresh_only"):
            spec.update(reads=[], affects=[])
        if source == "coarse" and spec["kind"] == "read":
            spec["fresh_class"] = None
        if source == "tags_only":
            spec["fresh_class"] = manual[name]["fresh_class"]
    return predicted


def evaluate(task, source, selection):
    selectors = (
        {
            (m, b): Selector(m)
            for m in ("base", "reuse", "skip", "cost", "reuse_cost")
            for b in (512, 2048, 8192)
        }
        if selection
        else {}
    )
    records = defaultdict(Counter)
    build, next_calls, initialize = (
        harness.build_runtime,
        harness.TurnScript.next_calls,
        harness.TurnScript.__init__,
    )
    history, shown = {}, set()
    turn = -1

    def capture(*args, **kw):
        nonlocal runtime
        runtime = build(*args, **kw)
        return runtime

    def start(script, *args):
        nonlocal turn
        turn += 1
        shown.clear()
        initialize(script, *args)

    def measure(script):
        question = task["turns"][turn]
        valid = dict(runtime.iter_valid_reads())
        scopes = {json.loads(i)[0] for i in valid}
        params = dict(
            limit=24,
            full_max_bytes=1024,
            question=question,
            order="recent",
            match="v1",
            history=history,
        )
        # Cold viewer probe: no previous turn visible, current turn reads excluded.
        blocks = {}
        for key, selector in selectors.items():
            start_ns = perf_counter_ns()
            blocks[key] = selector.publish(runtime, scopes, key[1], shown, {}, **params)
            records[key]["probe_ns"] += perf_counter_ns() - start_ns
        calls = next_calls(script)
        called = {
            (c["name"], json.dumps(c["arguments"], sort_keys=True)) for c in calls or []
        }
        needed = set()
        arg_values = set().union(*(pilot.tokens(c["arguments"]) for c in calls or []))
        used_values = arg_values & set().union(
            *(pilot.tokens(v) for i, v in valid.items() if i not in shown)
        )
        for i in valid:
            _, n, a = json.loads(i)
            if i not in shown and (n, json.dumps(a, sort_keys=True)) in called:
                needed.add(i)
        for key, (items, size, ids) in blocks.items():
            r = records[key]
            r.update(
                decisions=1,
                byte_count=size,
                targets=len(needed),
                covered=len(needed & set(ids)),
                values=len(used_values),
                visible_values=len(
                    used_values
                    & set().union(*(pilot.tokens(item.get("values")) for item in items))
                ),
            )
            selectors[key].observe(calls or [])
        for c in calls or []:
            for sc in scopes | {"lab:" + task["id"]}:
                i = json.dumps([sc, c["name"], c["arguments"]], sort_keys=True)
                shown.add(i)
                history.setdefault(i, {"asked_with": []})["asked_with"].extend(
                    pub.clauses(question)
                )
        return calls

    runtime = None
    with ExitStack() as stack:
        if source in ("inferred", "replan"):
            stack.enter_context(
                patch.object(harness, "degrade_contract", pilot.inferred)
            )
        if source in ("coarse", "tags_only", "fresh_only"):
            from functools import partial

            stack.enter_context(
                patch.object(
                    harness,
                    "degrade_contract",
                    partial(partial_contract, source=source),
                )
            )
        if selection:
            stack.enter_context(patch.object(harness, "build_runtime", capture))
            stack.enter_context(patch.object(harness.TurnScript, "__init__", start))
            stack.enter_context(patch.object(harness.TurnScript, "next_calls", measure))
        row = harness.run_gold(
            task,
            POLICY,
            contract_level="annotations" if source == "annotations" else "full",
        )
    return dict(
        task=task["id"],
        contract=source,
        requests=row["requests"],
        success=row["oracle"]["success"],
        hits=row["hits"]["M2_hits"],
        delivery=row["delivery"],
        selection={f"{m}-{b}": v for (m, b), v in records.items()},
    )


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    parser = argparse.ArgumentParser()
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--replan", action="store_true")
    parser.add_argument("--recon", action="store_true")
    opt = parser.parse_args()
    if opt.calibrate:
        print(json.dumps(calibration(), indent=2))
    elif opt.recon:
        cases = json.loads((ROOT / "data/smoke-cases.json").read_text())["cases"]
        rows = [
            evaluate(TASKS[c["task_id"]], "full", True)
            for c in cases
            if c.get("source_dataset") in {"appworld", "bfcl", "tau2"}
            and c["split"] == "dev"
        ]
        (OUT / "recon-gold.json").write_text(json.dumps(rows, indent=2))
    else:
        if opt.replan:
            pilot.PLAN = json.loads((OUT / "replan.json").read_text())
        rows = [
            evaluate(TASKS[k], s, s == "full")
            for k in core + team
            for s in (
                ("replan",)
                if opt.replan
                else (
                    "full",
                    "annotations",
                    "coarse",
                    "tags_only",
                    "fresh_only",
                    "inferred",
                )
            )
        ]
        (OUT / ("replan-gold.json" if opt.replan else "gold.json")).write_text(
            json.dumps(rows, indent=2)
        )
