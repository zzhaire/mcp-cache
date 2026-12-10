"""适用面：按对象和字段披露在主表上有多少轮真的用得上（参考解，不花模型）。

12-09 的跨案例实测里，按字段披露在 5 例 dev 上只省 0.7% 的全程 token，而且 5 例里
有 3 例的重读比完整披露还多——投影在那几例上根本没触发。这个脚本先离线数清楚
"触发面"有多大，再决定要不要把它做成 ``ours`` 的策略项（见
``docs/combo-results.md`` 和 ``docs/field-*``）。

判据照着机制本身来。按字段披露唯一能省下一轮的情形是：**本轮答案要的那些读取，
整条发布装不进预算，只发要用的字段就装得下**。所以每个加问轮量三件事：

- ``held``：答案要用的读取，host 此刻确实持有且可发布的有几条；
- ``结构``：这些读取里有 ≥2 条是同一个工具的不同成员（"一个对象 + 多成员"），
  而且要用的字段严格少于整条记录的字段（"少字段"）；
- ``机会``：整条发（``disclose_all``）超预算或超条数，投影到所需字段就装得下。

参考解是完美智能体，照 gold 发请求，所以这是上限而不是活跑数字
（``scripts/combo_estimate.py`` 同一口径）。本脚本在每次决策后额外调一次
收集器做测量，会扰动缓存命中计数，因此**只报结构计数，不报这次运行的效率指标**。

usage: python -m scripts.projection_opportunity [--cases data/main-v3-cases.json]
                                                [--policy configs/experiments/exp3-ours-ttl8.json]
                                                [--limit N] [--per-case]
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
from exp_core.settings import DATA, ROOT
from ours import publication as pub

KEEP = ("_id", "id", "title", "name")  # identity keys a projection always keeps


def _keep_key(key):
    return any(str(key) == k or str(key).endswith(k) for k in KEEP)


def project(value, paths):
    """``value`` pruned to the probe ``paths``, plus the identity keys."""
    if not paths:
        return value
    if isinstance(value, dict):
        wanted = {p[0] for p in paths if p}
        out = {k: v for k, v in value.items() if k in wanted or _keep_key(k)}
        for key in wanted:
            deeper = [p[1:] for p in paths if p and p[0] == key and len(p) > 1]
            if deeper and key in out:
                out[key] = project(out[key], deeper)
        omitted = sorted(str(k) for k in value if k not in out)
        if omitted:
            out["_omitted"] = omitted
        return out
    if isinstance(value, list):
        rows = {p[0] for p in paths if p and isinstance(p[0], int)}
        if not rows:
            return value
        out = []
        for index in sorted(rows):
            if index < len(value):
                deeper = [p[1:] for p in paths if p and p[0] == index and len(p) > 1]
                out.append(project(value[index], deeper))
        return out
    return value


def resolves(value, path):
    """Whether ``path`` reaches a value that was actually published."""
    for step in path:
        if isinstance(value, dict):
            if step not in value:
                return False
            value = value[step]
        elif isinstance(value, list) and isinstance(step, int):
            if step >= len(value):
                return False
            value = value[step]
        else:
            return False
    return True


def covers(published, needed):
    """The needed field paths the arm's own block already delivers."""
    index = {}
    for item in published:
        name = item.get("call") or item.get("name")
        index.setdefault((name, json.dumps(item.get("arguments"), sort_keys=True,
                                           default=str)), []).append(item)
    delivered, missing_item, field_dropped = 0, 0, 0
    for key, paths in needed.items():
        items = index.get(key, [])
        for path in paths:
            if any("values" in item and resolves(item["values"], path) for item in items):
                delivered += 1
            elif any("values" in item for item in items):
                # The read is in the block, but this field is not in it: the
                # value was cut to ``full_max_bytes`` (``_omitted``). This is
                # the one a field projection fixes.
                field_dropped += 1
            else:
                # The read was not selected at all: relevance or budget.
                missing_item += 1
    return delivered, missing_item, field_dropped


def measure(task, rows):
    """A wrapper for ``collect_replacements`` that records each turn's chance."""
    turns = {text: index for index, text in enumerate(task["turns"])}
    probes = defaultdict(list)
    for probe in task["overlay"]["probes"]:
        probes[probe["turn"]].append(probe)
    real = pub.collect_replacements
    seen = set()

    def wrapper(runtime, scope, budget, shown, visible, limit=12, **options):
        published = real(runtime, scope, budget, shown, visible, limit, **options)
        turn = turns.get(options.get("question"))
        if turn is None or turn in seen or not probes.get(turn):
            return published
        seen.add(turn)
        # After the real selection, so this turn's block is untouched by it.
        items, _, identities = real(runtime, scope, 1 << 30, set(), visible, 1 << 20,
                                    full_max_bytes=options.get("full_max_bytes", 1024),
                                    disclose_all=True)
        held = {}
        for item in items:
            held[(item["call"], json.dumps(item["arguments"], sort_keys=True, default=str))] = item
        needed, groups = {}, defaultdict(set)
        for probe in probes[turn]:
            key = (probe["call"]["name"],
                   json.dumps(pub._arguments(probe["call"]["arguments"]), sort_keys=True,
                              default=str))
            if key in held:
                needed.setdefault(key, []).append(list(probe["field"]))
                groups[probe["call"]["name"]].add(key)
        if not needed:
            rows.append({"turn": turn, "held": 0})
            return published
        full = [held[key] for key in needed]
        small = [{**held[key], "values": project(held[key]["values"], paths)}
                 for key, paths in needed.items()]
        fields_present = sum(len(i["values"]) if isinstance(i["values"], dict) else 1
                             for i in full)
        fields_needed = sum(len(i["values"]) if isinstance(i["values"], dict) else 1
                            for i in small)
        full_bytes = sum(pub._json_bytes(i) for i in full)
        small_bytes = sum(pub._json_bytes(i) for i in small)
        asked = sum(len(paths) for paths in needed.values())
        delivered, missing_item, field_dropped = covers(published[0], needed)
        rows.append({
            "turn": turn, "held": len(needed), "members": max(len(g) for g in groups.values()),
            "asked": asked, "delivered": delivered,
            "missing_item": missing_item, "field_dropped": field_dropped,
            "fields_present": fields_present, "fields_needed": fields_needed,
            "full_bytes": full_bytes, "projected_bytes": small_bytes,
            "budget": budget, "limit": limit,
            "fits_full": full_bytes <= budget and len(full) <= limit,
            "fits_projected": small_bytes <= budget and len(small) <= limit,
        })
        return published

    return wrapper


def run(task_id, task, policy, rows):
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(runner, "generate", scripted_agent(task)), \
            mock.patch.object(runner, "collect_replacements", measure(task, rows)), \
            mock.patch("builtins.print"):
        return runner.run_task("lab", task_id, "ref", "ours", Path(tmp),
                               max_steps=script_budget(task), policy=policy,
                               case_id=task_id, case_split="heldout", seed=SEED)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=DATA / "main-v3-cases.json")
    parser.add_argument("--policy", type=Path,
                        default=ROOT / "configs/experiments/exp3-ours-ttl8.json")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--per-case", action="store_true")
    args = parser.parse_args()
    policy = json.loads(args.policy.read_text())
    policy.pop("note", None)
    tasks = load_tasks()
    cases = json.loads(args.cases.read_text())["cases"]
    cases = cases[:args.limit] if args.limit else cases
    print(f"{len(cases)} 例（{args.cases.name}，策略 {args.policy.name}，参考解）")
    per_dataset = defaultdict(list)
    for case in cases:
        rows = []
        run(case["task_id"], tasks[case["task_id"]], policy, rows)
        per_dataset[case.get("source_dataset", "?")].append((case["task_id"], rows))
        if args.per_case:
            chance = [r for r in rows if r.get("fits_projected")
                      and r.get("delivered", 0) < r.get("asked", 0)]
            print(f"  {case['task_id']:<40} 加问轮 {len(rows):>2}  "
                  f"持有 {sum(bool(r['held']) for r in rows):>2}  机会 {len(chance):>2}")
    print(f"\n{'数据集':<10}{'例':>4}{'加问轮':>7}{'持有读取':>9}{'有结构':>8}"
          f"{'块没交付':>10}{'投影装得下':>11}{'机会轮':>8}{'字节压到':>9}"
          f"{'没选上':>8}{'字段被砍':>9}")
    totals = defaultdict(int)
    shrink_all = []
    for dataset, entries in sorted(per_dataset.items()):
        rows = [r for _, case_rows in entries for r in case_rows]
        held = [r for r in rows if r.get("held")]
        structure = [r for r in held if r["members"] >= 2
                     and r["fields_needed"] < r["fields_present"]]
        short = [r for r in held if r["delivered"] < r["asked"]]
        chance = [r for r in short if r["fits_projected"]]
        shrink = [r["projected_bytes"] / r["full_bytes"] for r in held if r["full_bytes"]]
        dropped = sum(r["field_dropped"] for r in short)
        absent = sum(r["missing_item"] for r in short)
        shrink_all += shrink
        for name, value in (("cases", len(entries)), ("rows", len(rows)), ("held", len(held)),
                            ("structure", len(structure)), ("short", len(short)),
                            ("chance", len(chance)), ("absent", absent), ("dropped", dropped)):
            totals[name] += value
        print(f"{dataset:<10}{len(entries):>4}{len(rows):>7}{len(held):>9}{len(structure):>8}"
              f"{len(short):>11}{sum(r['fits_projected'] for r in short):>11}"
              f"{len(chance):>8}"
              f"{(statistics.median(shrink) * 100 if shrink else 0):>8.0f}%"
              f"{absent:>9}{dropped:>9}")
    print(f"{'合计':<10}{totals['cases']:>4}{totals['rows']:>7}{totals['held']:>9}"
          f"{totals['structure']:>8}{totals['short']:>11}{totals['chance']:>11}"
          f"{totals['chance']:>8}"
          f"{(statistics.median(shrink_all) * 100 if shrink_all else 0):>8.0f}%"
          f"{totals['absent']:>9}{totals['dropped']:>9}")
    print("\n机会轮 = 本轮的块没把答案要用的字段交给模型（它只能自己再读一次），"
          "而投影到所需字段在同预算下装得下。"
          "\n没选上 = 这条读取整条都不在块里（相关性或预算）；字段被砍 = 读取在块里，"
          "但要用的字段被 full_max_bytes 截掉了（``_omitted``）——只有后者是字段投影治的。"
          "\n参考解是上限；本次运行的效率指标不可用（测量会多调一次收集器）。")


if __name__ == "__main__":
    main()
