"""The case sets, chosen for efficiency (docs/main-set-draft.md, R1-R8):
``./run sets-select`` writes three files in ``data/``.

- ``main-cases.json``: the main table. Heldout source tasks only, and only the
  families where a host can fairly do work for the agent (R4): the value is not
  in front of the model (revisit after the history was compacted, handoff to
  another agent) or the sign-in changed (expired, revoked).
- ``appendix-cases.json``: the overhead and staleness check (R5, narrowed on
  2026-12-04). Values that somebody else changes, slowly or often
  (``APPENDIX``): nothing may be reused there, so they show what the method
  costs without reuse and that it does not hand over a stale value. From the
  main set's source tasks in pool order, at most ``APPENDIX_SOURCES`` per
  dataset, one case of each such family per source task; plus our own control
  with nothing to reuse. Other families (asking again, reading after a write,
  the catalog, faults on writes) are left out: they are not what the paper
  claims.
- ``smoke-cases.json``: the smoke suite, from the dev split only: two cases of
  each R4 family per dataset (from different source tasks where possible), and
  our own session relay and its control.

A rebuilt case (``data/recon``) is eligible when its reference solution
  - takes at most 16 steps in every turn, the protocol's cap (R2),
  - takes at most 10 steps in the first turn: turn 1 is the original task,
    with nothing to reuse yet, and a long one dilutes every saving (R2, decided
    2026-12-04),
  - and passes on the server without a cache; for a lost reply or request,
    where running without a cache applies the write twice by construction,
    under the fixed-rule baseline of equal capability (``strong``).
Heldout source tasks a real model ran on before the freeze (``TOUCHED``) are
left out (R3). The heldout source tasks are taken in the pool's hash order
(data/prepare.py), at most ``PER_DATASET`` per dataset, each one only if it has
an eligible R4 case (R6).

``order`` says in what order to run the cases so that a prefix is balanced
(R7): datasets take turns, and within a dataset the source tasks take turns,
each giving its cases ranked by ``sha256(seed:case_id)``. Statistics treat the
source task as the unit. The selector never reads a result of any method.
"""
import hashlib
import json
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

from exp_core.settings import DATA

SEED = 20261116
DATASETS = ("appworld", "bfcl", "tau2")
MAIN = ("gain_revisit", "gain_handoff", "auth_expiry", "auth_revoked")
TURN_CAP = 16
FIRST_TURN_CAP = 10
PER_DATASET = 20
SMOKE_PER_MAIN_FAMILY = 2
APPENDIX = ("external_slow", "external_volatile")
APPENDIX_SOURCES = 8
OUTPUTS = {name: DATA / f"{name}-cases.json" for name in ("main", "appendix", "smoke")}
# The store each family exercises.
STORES = {
    "catalog": "M1", "repeat_read": "M2", "write_then_read": "M2", "gain_handoff": "M2",
    "gain_revisit": "M2", "external_slow": "M2", "external_volatile": "M2",
    "auth_expiry": "M3", "auth_revoked": "M3", "transient": "M4",
    "lost_ack_keyed": "M4", "lost_request_keyed": "M4",
    "lost_ack_unkeyed": "M4", "lost_request_unkeyed": "M4",
}
# Nothing is saved here by answering from a cache; answering from it is wrong.
ADVERSE = ("external_slow", "external_volatile", "auth_revoked")
# Heldout source tasks a real model ran on before the freeze (results/recon-real-pilot*,
# recon-real-163-fix, recon-gain-*): seen, so not held out any more.
TOUCHED = {
    "appworld": {"07b42fd_2", "e85d92a_1"},
    "bfcl": {"multi_turn_base_163"},
    "tau2": {"[mobile_data_issue]data_usage_exceeded|user_abroad_roaming_enabled_off"
             "[PERSONA:Easy]"},
}
# Our own cases in the smoke suite: (case_id, file, counts for the main table).
OWN = (("lab-gain-relay", "lab-gain-cases.json", True),
       ("lab-gain-control", "lab-gain-cases.json", False))


def _cases(name):
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8"))["cases"] if path.is_file() else []


def _rank(key):
    return hashlib.sha256(f"{SEED}:{key}".encode()).hexdigest()


def _method(family):
    return "strong" if family.startswith("lost_") else "bare"


_TASKS = None


def _tasks():
    global _TASKS
    if _TASKS is None:
        from exp_core.lab.harness import load_tasks
        _TASKS = load_tasks()
    return _TASKS


def _solvable(item):
    task_id, family = item
    from exp_core import runner
    from exp_core.lab.harness import run_gold
    run = run_gold(_tasks()[task_id], runner.resolve_policy(_method(family), None), seed=SEED)
    return task_id, bool(run["oracle"]["success"])


def _steps(task_id):
    return [len(turn["steps"]) for turn in _tasks()[task_id]["gold"]]


def _interleave(queues):
    out = []
    queues = [list(q) for q in queues]
    while any(queues):
        for queue in queues:
            if queue:
                out.append(queue.pop(0))
    return out


def select(workers=None):
    """``({"main": [...], "appendix": [...], "smoke": [...]}, stats)``."""
    manifest = json.loads((DATA / "manifest.json").read_text())
    cases = {d: _cases(f"recon-{d}-cases.json") for d in DATASETS}
    for dataset, items in cases.items():
        if not items:
            raise ValueError(f"recon-{dataset}-cases.json is missing: run ./run recon-build")
    steps = {c["task_id"]: _steps(c["task_id"]) for d in DATASETS for c in cases[d]}
    todo = sorted({(c["task_id"], c["scenario"]) for d in DATASETS for c in cases[d]
                   if max(steps[c["task_id"]]) <= TURN_CAP
                   and steps[c["task_id"]][0] <= FIRST_TURN_CAP
                   and (c["split"] == "dev" or c["source_task_id"] not in TOUCHED[d])})
    with ProcessPoolExecutor(max_workers=workers or min(8, os.cpu_count() or 1)) as pool:
        solvable = dict(pool.map(_solvable, todo, chunksize=4))
    excluded = Counter()

    def eligible(c):
        s = steps[c["task_id"]]
        if max(s) > TURN_CAP:
            excluded[(c["split"], f"over {TURN_CAP} steps in a turn")] += 1
        elif s[0] > FIRST_TURN_CAP:
            excluded[(c["split"], f"turn 1 over {FIRST_TURN_CAP} steps")] += 1
        elif not solvable.get(c["task_id"]):
            excluded[(c["split"], "reference fails without a cache")] += 1
        else:
            return True
        return False

    def entry(c, dataset):
        family = c["scenario"]
        return {"case_id": c["case_id"], "dataset": "lab", "task_id": c["task_id"],
                "scenario": family, "split": c["split"], "augmented": False,
                "augmentation": None, "source_dataset": dataset,
                "source_task_id": c["source_task_id"], "main": family in MAIN,
                "stores": [STORES[family]], "adverse": family in ADVERSE,
                "solvable_under": _method(family)}

    # Main set and appendix: heldout source tasks in pool order.
    main_q, appendix_q, sources = [], [], {}
    for d in DATASETS:
        by_source = defaultdict(list)
        for c in cases[d]:
            if c["split"] == "heldout":
                by_source[c["source_task_id"]].append(c)
        picked = []
        for source in manifest["datasets"][d]["heldout"]:
            if source in TOUCHED[d]:
                continue
            good = [c for c in by_source.get(source, []) if eligible(c)]
            if any(c["scenario"] in MAIN for c in good):
                picked.append(good)
            if len(picked) == PER_DATASET:
                break
        sources[d] = [good[0]["source_task_id"] for good in picked]
        main_q.append(_interleave(
            sorted((entry(c, d) for c in good if c["scenario"] in MAIN),
                   key=lambda e: _rank(e["case_id"]))
            for good in picked))
        lists = []
        for good in picked:
            ranked = sorted((c for c in good if c["scenario"] in APPENDIX),
                            key=lambda c: _rank(c["case_id"]))
            one = [next(c for c in ranked if c["scenario"] == f)
                   for f in APPENDIX if any(c["scenario"] == f for c in ranked)]
            if one:
                lists.append([entry(c, d) for c in one])
            if len(lists) == APPENDIX_SOURCES:
                break
        appendix_q.append(_interleave(lists))

    # Smoke suite: dev source tasks.
    smoke = []

    def dev_pool(d, family):
        return sorted((c for c in cases[d] if c["split"] == "dev"
                       and c["scenario"] == family and eligible(c)),
                      key=lambda c: _rank(c["case_id"]))

    for d in DATASETS:
        for family in MAIN:
            used, got = set(), []
            for c in dev_pool(d, family):
                if c["source_task_id"] not in used:
                    got.append(c)
                    used.add(c["source_task_id"])
                if len(got) == SMOKE_PER_MAIN_FAMILY:
                    break
            smoke += [entry(c, d) for c in got]
    own = {}
    for case_id, name, main in OWN:
        c = next(c for c in _cases(name) if c["case_id"] == case_id)
        own[case_id] = {**c, "main": main, "source_dataset": "lab", "source_task_id": case_id}
    smoke += list(own.values())
    appendix = _interleave(appendix_q) + [own["lab-gain-control"]]

    sets = {"main": _interleave(main_q), "appendix": appendix, "smoke": smoke}
    sets = {name: [{**c, "order": i} for i, c in enumerate(items)] for name, items in sets.items()}

    def summary(items):
        families, srcs = defaultdict(Counter), defaultdict(set)
        for c in items:
            families[c["source_dataset"]][c["scenario"]] += 1
            srcs[c["source_dataset"]].add(c["source_task_id"])
        return {d: {"cases": sum(families[d].values()), "sources": len(srcs[d]),
                    "families": dict(sorted(families[d].items()))} for d in sorted(families)}

    stats = {name: summary(items) for name, items in sets.items()}
    stats["sources"] = sources
    stats["excluded"] = {f"{k[0]}: {k[1]}": v for k, v in sorted(excluded.items())}
    return sets, stats


NOTES = {
    "main": "主表：留出集原任务（每个数据集按哈希顺序最多 20 个），只收回访、交接、登录过期、登录作废 4 族。",
    "appendix": "附录开销和过时检查集：主表原任务上的外部慢变、外部易变两族（每个数据集最多 8 个原任务，每族每个原任务 1 例），加无可复用内容的对照。",
    "smoke": "冒烟集：全部来自开发集。主表 4 族每个数据集各 2 例，另加会话接力和对照。",
}


def main(argv=None):
    sets, stats = select()
    for name, items in sets.items():
        OUTPUTS[name].write_text(json.dumps({
            "version": f"{name}-2026-12-04", "suite": "lab", "seed": SEED,
            "rules": "data/select_sets.py; docs/main-set-draft.md R1-R8",
            "note": NOTES[name], "cases": items}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        print(f"{name}: {len(items)} cases -> {OUTPUTS[name].relative_to(DATA.parent)}")
    print(json.dumps({k: stats[k] for k in ("main", "appendix", "smoke", "excluded")},
                     ensure_ascii=False, indent=1))
    return 0
