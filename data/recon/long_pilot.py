"""Pilot family: long sessions whose values drift at a case-specific rate.

Each rebuilt source task yields three cases that differ only in how often the
values the user keeps asking about are changed from outside between turns:
``long_none`` (never), ``long_low`` (once), ``long_high`` (every other turn).
The user never says "again" or "current": the host cannot tell from the
wording whether a value is still good. A fixed renew rule therefore either
re-reads everything (wasted in ``long_none``) or nothing (stale in
``long_high``); only a rule that learns the case's drift can do both.

Built for the per-case adaptation pilot (docs/long-pilot.md); dev tasks only.
"""
import copy
import json

from data.recon.overlays import _build, probe_turn
from exp_core.settings import DATA

TURNS = 10          # probe turns after the original task
DRIFTS = ("none", "low", "high")


def _plan(slow):
    """Which slow probes each added turn asks for: all, then rotating subsets."""
    out = []
    for index in range(TURNS):
        if index % 3 == 0 or len(slow) == 1:
            out.append(slow)
        else:
            k = index % len(slow)
            out.append(slow[k:] + slow[:k] if index % 3 == 1 else slow[k:k + 1])
    return out


def _events(slow, n, drift):
    movers = [p for p in slow if p.get("event")]
    if drift == "none" or not movers:
        return []
    events = []
    if drift == "low":
        return [{"at_turn": n + TURNS // 2, **copy.deepcopy(movers[0]["event"])}]
    for p in movers:
        repeatable = p["event"].get("kind") == "add"
        for at in range(n + 2, n + TURNS, 2):
            events.append({"at_turn": at, **copy.deepcopy(p["event"])})
            if not repeatable:
                break  # a "set" changes the value once
    return events


def long_cases(base, probes, base_errors):
    slow = [p for p in probes if p["fresh"] == "slow"]
    if not any(p.get("event") for p in slow):
        return []
    n = len(base["turns"])
    plan = _plan(slow)
    asks = [probe_turn(group) for group in plan]
    checked = [(n + i, group) for i, group in enumerate(plan)]
    out = []
    for drift in DRIFTS:
        task = _build(base, f"long_{drift}", base["turns"] + [t for t, _ in asks],
                      base["gold"] + [g for _, g in asks], checked, base_errors,
                      events=_events(slow, n, drift))
        if task is None:
            return []  # keep the three variants together or not at all
        task["overlay"]["non_idempotent"] = []
        out.append(task)
    return out


def build(per_dataset=4):
    from data.recon import appworld, bfcl, tau2
    from data.recon.common import reference
    manifest = json.loads((DATA / "manifest.json").read_text())["datasets"]
    tasks, cases = [], []

    def accept(dataset, entry_id, built):
        for task in built:
            tasks.append(task)
            cases.append({"case_id": task["id"], "dataset": "lab", "task_id": task["id"],
                          "scenario": task["family"], "split": "dev",
                          "source_dataset": dataset, "source_task_id": entry_id,
                          "augmented": False, "augmentation": None})

    def short_enough(base):
        return len(base["gold"][0]["steps"]) <= 10

    count = 0
    for entry in json.loads((DATA / "appworld-tasks.json").read_text()):
        if count >= per_dataset or entry["id"] not in manifest["appworld"]["dev"]:
            continue
        base, domain = appworld.base_task(entry)
        if not short_enough(base):
            continue
        own = reference({**{k: v for k, v in base.items() if k != "prelude"}, "events": []})
        built = long_cases(base, appworld.probes(base, domain), len(own["errors"]))
        if built:
            accept("appworld", entry["id"], built)
            count += 1
    count = 0
    oracle = json.loads((DATA / "bfcl-oracle.json").read_text())
    for entry in json.loads((DATA / "bfcl-tasks.json").read_text()):
        if count >= per_dataset or entry["id"] not in manifest["bfcl"]["dev"]:
            continue
        base = bfcl.base_task(entry, oracle[entry["id"]]["ground_truth"])
        if not short_enough(base):
            continue
        errors = len(reference({**base, "events": []})["errors"])
        built = long_cases(base, bfcl.probes(base), errors)
        if built:
            accept("bfcl", entry["id"], built)
            count += 1
    count = 0
    for index, entry in enumerate(json.loads((DATA / "tau2-tasks.json").read_text())):
        if count >= per_dataset or entry["id"] not in manifest["tau2"]["dev"]:
            continue
        base, domain = tau2.base_task({**entry, "_index": index})
        errors = len(reference({**base, "events": []})["errors"])
        built = long_cases(base, tau2.probes(base), errors)
        if built:
            accept("tau2", entry["id"], built)
            count += 1
    return tasks, cases


if __name__ == "__main__":
    import sys
    tasks, cases = build()
    out = sys.argv[1]
    json.dump({"tasks": tasks, "cases": cases}, open(out, "w"), ensure_ascii=False)
    from collections import Counter
    print(len(tasks), Counter(c["source_dataset"] for c in cases))
