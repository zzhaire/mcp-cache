"""Freeze the formal set: ``./run formal-select`` writes ``data/formal-cases.json``.

The formal set is every rebuilt case (``data/recon``) of the heldout source
tasks, minus the source tasks a real model had already been run on before the
algorithm was frozen (``TOUCHED``: pilots and reruns of 2026-11 and -12). The
split is by source task, fixed when the cases were built: no source task of the
formal set is in the dev split, where the smoke suite, the parameter fitting
(``./run adapt``) and every design decision were made.

A case also has to be solvable: its scripted reference solution passes on the
server without any cache, or, for a lost reply or request, under the fixed-rule
baseline (``strong``), since without a cache the write is applied twice by
construction. The selector never reads a result of any method.

``order`` says in what order to run the cases, so that if time runs out a
prefix is still balanced: datasets take turns, and within a dataset the source
tasks take turns, each source task's cases ranked by ``sha256(seed:case_id)``.
Statistics should treat the source task as the unit (cases of one source task
share its environment and user turns): 26 source tasks, not 259 cases.
"""
import json
from collections import defaultdict

from data.select_smoke import ADVERSE, DATASETS, EXTRA, FAMILIES, SEED, _cases, _rank, _solvable
from exp_core.settings import DATA

OUTPUT = DATA / "formal-cases.json"
# Heldout source tasks a real model ran on before the freeze (results/recon-real-pilot*,
# recon-real-163-fix, recon-gain-*): seen, so not held out any more.
TOUCHED = {
    "appworld": {"07b42fd_2", "e85d92a_1"},
    "bfcl": {"multi_turn_base_163"},
    "tau2": {"[mobile_data_issue]data_usage_exceeded|user_abroad_roaming_enabled_off"
             "[PERSONA:Easy]"},
}
STORES = {family: store for family, (store, _) in {**FAMILIES, **EXTRA}.items()}
STORES["lost_ack_keyed"] = "M4"


def _method(family):
    return "strong" if family.startswith("lost_") else "bare"


def select():
    from exp_core.lab.harness import load_tasks
    tasks = load_tasks()
    queues = []
    for dataset in DATASETS:
        by_source = defaultdict(list)
        for case in _cases(f"recon-{dataset}-cases.json"):
            if case["split"] != "heldout" or case["source_task_id"] in TOUCHED[dataset]:
                continue
            family = case["scenario"]
            if family not in STORES:
                raise ValueError(f"{case['case_id']}: family {family} has no store")
            if not _solvable(tasks[case["task_id"]], _method(family)):
                continue
            by_source[case["source_task_id"]].append({
                "case_id": case["case_id"], "dataset": "lab", "task_id": case["task_id"],
                "scenario": family, "split": "heldout", "augmented": False,
                "augmentation": None, "source_dataset": dataset,
                "source_task_id": case["source_task_id"], "stores": [STORES[family]],
                "adverse": family in ADVERSE, "solvable_under": _method(family)})
        # Source tasks take turns, each giving its next case by rank.
        lists = [sorted(cases, key=lambda c: _rank(c["case_id"]))
                 for _, cases in sorted(by_source.items(), key=lambda kv: _rank(kv[0]))]
        queue = []
        while any(lists):
            for cases in lists:
                if cases:
                    queue.append(cases.pop(0))
        queues.append(queue)
    chosen = []
    while any(queues):
        for queue in queues:
            if queue:
                chosen.append({**queue.pop(0), "order": len(chosen)})
    return chosen


def main(argv=None):
    cases = select()
    sources = {(c["source_dataset"], c["source_task_id"]) for c in cases}
    count = {d: sum(c["source_dataset"] == d for c in cases) for d in DATASETS}
    OUTPUT.write_text(json.dumps({
        "version": "formal-v1", "suite": "lab", "seed": SEED,
        "note": f"正式集：{len(cases)} 条 case，来自 {len(sources)} 个留出的原始任务"
                f"（AppWorld {count['appworld']}、BFCL {count['bfcl']}、τ² {count['tau2']}）。"
                "按原始任务划分，和开发集（冒烟集、自动定参、所有设计决定）不共用原始任务；"
                "冻结前被真实模型跑过的 4 个留出任务已去掉。由 data/select_formal.py 选出，"
                "不读取任何方法的结果。按 order 的顺序跑，前缀也是均衡的。"
                "统计以原始任务为单位。",
        "cases": cases}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for dataset in DATASETS:
        families = defaultdict(int)
        for case in cases:
            if case["source_dataset"] == dataset:
                families[case["scenario"]] += 1
        print(f"{dataset:9}{count[dataset]:4} cases  " + " ".join(
            f"{k}={v}" for k, v in sorted(families.items())))
    print(f"{len(cases)} cases from {len(sources)} source tasks -> "
          f"{OUTPUT.relative_to(DATA.parent)}")
    return 0
