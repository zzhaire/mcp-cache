"""Freeze the smoke suite: ``./run smoke-select`` writes ``data/smoke-cases.json``.

Twenty-seven cases come from the public benchmarks rebuilt on the lab server
(``data/recon``): for each of AppWorld, BFCL and tau2-bench, one case of each
of nine scenario families. Six families are where a cache has something to
save, so that every store has cases that exercise it. Three are where a cache
can hand over a wrong value (``ADVERSE``): a value somebody else changes,
slowly or often, and a session the server drops. A suite without them could
not show the method losing. Five more cases, one per family of the formal set
not among the nine (``EXTRA``), come from whichever dataset ranks first. Two
more are our own: the session relay and the control with nothing to reuse.
Every case is in the dev split; the formal set (data/select_formal.py) takes
only heldout source tasks, so the two never share an original task.

The selector never reads a result of the method under test. A rebuilt case is
eligible when it is in the dev split, was not used in an earlier pilot, and
its scripted solution passes on the server: without any cache for most
families; for a lost reply, where running without a cache applies the write
twice by construction, under the fixed-rule baseline of equal capability
(``strong``). Eligible cases are ranked by ``sha256(seed:case_id)`` and the
first one is taken, preferring a source task not yet used in that dataset.
"""
import hashlib
import json

from exp_core.settings import DATA

SEED = 20261116
OUTPUT = DATA / "smoke-cases.json"
DATASETS = ("appworld", "bfcl", "tau2")
# family -> (the store it exercises, the method its scripted solution must pass under)
FAMILIES = {
    "catalog": ("M1", "bare"),
    "repeat_read": ("M2", "bare"),
    "write_then_read": ("M2", "bare"),
    "gain_handoff": ("M2", "bare"),
    "auth_expiry": ("M3", "bare"),
    "lost_ack_keyed": ("M4", "strong"),
    "external_slow": ("M2", "bare"),
    "external_volatile": ("M2", "bare"),
    "auth_revoked": ("M3", "bare"),
}
# Families of the formal set that the nine above do not cover. The smoke suite
# takes one case of each, from whichever dataset ranks first, so that every
# family the formal runs meet has gone through the pipeline once.
EXTRA = {
    "gain_revisit": ("M2", "bare"),
    "transient": ("M4", "bare"),
    "lost_request_keyed": ("M4", "strong"),
    "lost_ack_unkeyed": ("M4", "strong"),
    "lost_request_unkeyed": ("M4", "strong"),
}
# Nothing here is saved by answering from the cache; answering from it is wrong.
ADVERSE = ("external_slow", "external_volatile", "auth_revoked")
PILOTS = ("recon-pilot-cases.json", "recon-gain-pilot-cases.json")
OWN = (("lab-gain-relay", "lab-gain-cases.json", ["M2", "M3", "M4"]),
       ("lab-gain-control", "lab-gain-cases.json", []))


def _cases(name):
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8"))["cases"] if path.is_file() else []


def _rank(case_id):
    return hashlib.sha256(f"{SEED}:{case_id}".encode()).hexdigest()


def _solvable(task, method):
    from exp_core import runner
    from exp_core.lab.harness import run_gold
    run = run_gold(task, runner.resolve_policy(method, None), seed=SEED)
    return bool(run["oracle"]["success"])


def select():
    from exp_core.lab.harness import load_tasks
    tasks = load_tasks()
    piloted = {case["case_id"] for name in PILOTS for case in _cases(name)}
    chosen = []
    for dataset in DATASETS:
        pool = _cases(f"recon-{dataset}-cases.json")
        if not pool:
            raise ValueError(f"recon-{dataset}-cases.json is missing: run ./run recon-build")
        used = set()
        for family, (store, method) in FAMILIES.items():
            ranked = sorted((c for c in pool if c["scenario"] == family and c["split"] == "dev"
                             and c["case_id"] not in piloted), key=lambda c: _rank(c["case_id"]))
            eligible = [c for c in ranked if _solvable(tasks[c["task_id"]], method)]
            if not eligible:
                raise ValueError(f"{dataset}/{family}: no eligible case")
            case = next((c for c in eligible if c["source_task_id"] not in used), eligible[0])
            used.add(case["source_task_id"])
            chosen.append({
                "case_id": case["case_id"], "dataset": "lab", "task_id": case["task_id"],
                "scenario": family, "split": "dev", "augmented": False, "augmentation": None,
                "source_dataset": dataset, "source_task_id": case["source_task_id"],
                "stores": [store],
                "adverse": family in ADVERSE,
                "eligible": len(eligible), "solvable_under": method})
    for family, (store, method) in EXTRA.items():
        pool = [c for dataset in DATASETS for c in _cases(f"recon-{dataset}-cases.json")
                if c["scenario"] == family and c["split"] == "dev"
                and c["case_id"] not in piloted]
        ranked = sorted(pool, key=lambda c: _rank(c["case_id"]))
        case = next((c for c in ranked if _solvable(tasks[c["task_id"]], method)), None)
        if case is None:
            raise ValueError(f"{family}: no eligible case")
        chosen.append({
            "case_id": case["case_id"], "dataset": "lab", "task_id": case["task_id"],
            "scenario": family, "split": "dev", "augmented": False, "augmentation": None,
            "source_dataset": case["source_dataset"],
            "source_task_id": case["source_task_id"], "stores": [store], "adverse": False,
            "solvable_under": method})
    for case_id, name, stores in OWN:
        case = next(c for c in _cases(name) if c["case_id"] == case_id)
        chosen.append({**case, "source_dataset": "lab", "stores": stores, "adverse": False})
    return chosen


def main(argv=None):
    cases = select()
    OUTPUT.write_text(json.dumps({
        "version": "smoke-v3", "suite": "lab", "seed": SEED,
        "note": f"{len(cases)} 条冒烟 case，全部来自开发集（split=dev），和正式集的原始任务不重叠。"
                "三个公开数据集各 9 类场景：6 类是缓存能省的（M1 到 M4 各有对应），3 类是缓存可能"
                "给出错值的（外部缓慢变化、外部频繁变化、服务器吊销登录，adverse 为 true）。"
                "正式集里另有 5 类场景（重问、临时故障、三种回复或请求丢失），各取 1 条。"
                "另加会话接力和无可复用内容的对照。"
                "由 data/select_smoke.py 按规则选出，不读取被测方法的任何结果。",
        "cases": cases}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for case in cases:
        print(f"{case['source_dataset']:9}{case['scenario']:19}{'+'.join(case['stores']) or '-':10}"
              f"{'会输' if case['adverse'] else '':5}{case['case_id']}")
    print(f"{len(cases)} cases -> {OUTPUT.relative_to(DATA.parent)}")
    return 0
