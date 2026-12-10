"""How much of the prompt would a relevance-filtered tool catalog save? (2026-12-09)

M1 caches the tool listing, so it saves the ``lab_list_tools`` round trip -- but
not one prompt byte: ``exp_core/runner.py`` re-lists per turn and splices the
whole listing into every model call's preamble. This script estimates what a
*partial* disclosure would save instead, without calling a model.

For every user turn of a case it rebuilds the listing the host would have
published that turn, then measures the bytes a disclosure rule would have sent
instead, and checks the rule against the reference solution: a rule that hides
a tool the gold calls that turn would have broken the task.

Rules. ``full`` is today's behaviour. ``oracle_turn`` and ``oracle_task`` need
information the host cannot have at the turn's start, so they are bounds, not
candidates. ``used_apps`` and ``keyword`` only look at the turn's own text and
at what earlier turns already did, so they are implementable.

The token figure is an estimate: listing bytes x the measured model calls of a
real run, over that run's measured input tokens, at BYTES_PER_TOKEN. It says
what share of the prompt the listing occupies, not a measured saving.

usage: python scripts/catalog_disclosure_estimate.py --set main-v2 \
           [--runs results/smoke-v3-exp1] [--method ours] [--out docs/....md]
"""
import argparse
import glob
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.lab.domains import make_world  # noqa: E402
from exp_core.lab.world import PAD_PREFIX  # noqa: E402

BYTES_PER_TOKEN = 4.0
# Words too common to tie a tool to a turn.
STOP = frozenset("""a an the and or of to for in on at by with from is are was were be been
this that these those it its my your our their me you i we they he she him her his
please tell show give list get set me also then do does did done need needs want
today now new all any each every both same other more most some no not can could
would should will shall may might must have has had how what which who whom whose
why when where if as than then so such very just only own again further once here
there about into over under between out off up down after before during while
task user account app apps call tool tools name value values thing things""".split())


def words(text):
    return {word for word in re.findall(r"[a-z]+", (text or "").lower())
            if len(word) > 2 and word not in STOP}


def listing_bytes(specs):
    """The bytes ``runner.py`` splices into the preamble for these tools."""
    return len(json.dumps([{"name": spec["name"], "description": spec["description"],
                            "parameters": spec["parameters"]} for spec in specs]))


def gold_calls(task):
    """``[{tool name}]`` per user turn of the reference solution."""
    out = []
    for turn in task.get("gold") or []:
        names = set()
        for step in turn.get("steps") or []:
            for call in step:
                names.add(call["name"])
        out.append(names)
    return out


def disclosures(specs, apps, needed, needed_all, text, used_tools, used_apps):
    """``{rule: [spec]}`` -- what each rule would have published this turn."""
    always = {name for name in apps if name.startswith("auth_") or name == "op_status"}

    def keep(predicate):
        return [spec for spec in specs
                if spec["name"] in always or predicate(spec["name"])]

    def relevant(name):
        if name in used_tools or apps.get(name) in used_apps:
            return True
        hay = words(name.replace("_", " "))
        spec = next(s for s in specs if s["name"] == name)
        return bool(words(text) & (hay | words(spec["description"])))

    return {
        "full": specs,
        "no_pad": keep(lambda name: not name.startswith(PAD_PREFIX)),
        "oracle_turn": keep(lambda name: name in needed),
        "oracle_task": keep(lambda name: name in needed_all),
        "used_apps": specs if not used_apps else keep(
            lambda name: apps.get(name) in used_apps),
        "keyword": specs if not used_apps and not words(text) else keep(relevant),
    }


RULES = ("full", "no_pad", "oracle_task", "oracle_turn", "used_apps", "keyword")
CAUSAL = ("used_apps", "keyword")


def walk(task):
    """Per-turn listing bytes and coverage for one case, by rule."""
    world = make_world(task)
    try:
        contract = world.contract()
        apps = {name: spec["app"] for name, spec in contract.items()}
        gold = gold_calls(task)
        needed_all = set().union(*gold) if gold else set()
        rows, used_tools, used_apps = [], set(), set()
        for index, text in enumerate(task["turns"]):
            world.advance(step=index, turn=index + 1)
            specs = world.catalog()["tools"]
            needed = gold[index] if index < len(gold) else set()
            published = disclosures(specs, apps, needed, needed_all, text,
                                    used_tools, used_apps)
            rows.append({rule: {
                "bytes": listing_bytes(sent),
                "misses": sorted(needed - {spec["name"] for spec in sent}),
            } for rule, sent in published.items()})
            used_tools |= needed
            used_apps |= {apps.get(name) for name in needed if apps.get(name)}
        return rows
    finally:
        world.close()


def measured(root, method):
    """``{task: (model_calls, input_tokens)}`` averaged over a real run's reps."""
    calls, tokens = defaultdict(list), defaultdict(list)
    for path in sorted(glob.glob(f"{root}/**/*.result.json", recursive=True)):
        row = json.loads(Path(path).read_text(encoding="utf-8"))
        if row.get("dataset") != "lab" or row.get("status") != "completed":
            continue
        if row.get("method") != method:
            continue
        calls[row["task_id"]].append(row.get("model_calls") or 0)
        tokens[row["task_id"]].append((row.get("input_tokens") or 0))
    return {task: (sum(calls[task]) / len(calls[task]),
                   sum(tokens[task]) / len(tokens[task])) for task in calls}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", default="main-v2")
    parser.add_argument("--runs", default="results/smoke-v3-exp1")
    parser.add_argument("--method", default="ours")
    parser.add_argument("--out")
    args = parser.parse_args()

    tasks = {}
    for path in sorted((ROOT / "data").glob("recon-*-tasks.json")):
        loaded = json.loads(path.read_text(encoding="utf-8"))
        tasks.update(loaded if isinstance(loaded, dict)
                     else {task["id"]: task for task in loaded})
    cases = json.loads((ROOT / "data" / f"{args.set}-cases.json").read_text(
        encoding="utf-8"))
    cases = cases["cases"] if isinstance(cases, dict) else cases
    runs = measured(ROOT / args.runs, args.method)

    by_family = defaultdict(lambda: defaultdict(lambda: {"bytes": 0, "turns": 0,
                                                         "miss_turns": 0, "misses": set()}))
    share = []
    for case in cases:
        task = tasks.get(case["task_id"])
        if task is None:
            continue
        rows = walk(task)
        family = task.get("family")
        for row in rows:
            for rule in RULES:
                cell = by_family[family][rule]
                cell["bytes"] += row[rule]["bytes"]
                cell["turns"] += 1
                if row[rule]["misses"]:
                    cell["miss_turns"] += 1
                    cell["misses"].update(row[rule]["misses"])
        if task["id"] in runs:
            calls, input_tokens = runs[task["id"]]
            per_turn = calls / max(1, len(rows))
            full = sum(row["full"]["bytes"] for row in rows) * per_turn
            share.append({"task": task["id"], "family": family,
                          "listing_tokens": full / BYTES_PER_TOKEN,
                          "input_tokens": input_tokens,
                          **{rule: sum(row[rule]["bytes"] for row in rows) * per_turn
                             / BYTES_PER_TOKEN for rule in RULES}})

    lines = [f"# 工具清单部分披露的离线估算（{args.set}）", "",
             "每一行是一条披露规则在该族所有用户轮上的平均清单字节，以及它有没有藏掉",
             "参考解那一轮真要用的工具（`漏` = 出现漏藏的轮数）。`full` 是现在的行为，",
             "`oracle_*` 用到了未来信息、只能当界，`used_apps` 和 `keyword` 是可实现的。", ""]
    families = sorted(by_family, key=lambda name: -by_family[name]["full"]["turns"])
    lines.append("| 族 | 轮数 | " + " | ".join(
        f"{rule} 字节/轮 (省%) · 漏" for rule in RULES) + " |")
    lines.append("|---|---:|" + "---:|" * len(RULES))
    for family in families:
        cells = by_family[family]
        base = cells["full"]["bytes"] / max(1, cells["full"]["turns"])
        row = [family, str(cells["full"]["turns"])]
        for rule in RULES:
            cell = cells[rule]
            mean = cell["bytes"] / max(1, cell["turns"])
            saved = "" if rule == "full" else f" ({(mean - base) / base * 100:+.0f}%)"
            row.append(f"{mean:,.0f}{saved} · {cell['miss_turns']}")
        lines.append("| " + " | ".join(row) + " |")

    if share:
        lines += ["", "## 换算成 token（按真实运行的调模型次数和 input token）", "",
                  f"清单字节 x 该 case 实测的调模型次数 / {BYTES_PER_TOKEN:g} 字节每 token，"
                  "除以实测 input token。这是清单占提示词的份额，不是实测节省。", "",
                  "| 族 | n | 清单占 input token | " + " | ".join(
                      f"{rule} 省 input" for rule in RULES if rule != "full") + " |",
                  "|---|---:|---:|" + "---:|" * (len(RULES) - 1)]
        grouped = defaultdict(list)
        for row in share:
            grouped[row["family"]].append(row)
        for family in sorted(grouped, key=lambda name: -len(grouped[name])):
            rows = grouped[family]
            total_input = sum(row["input_tokens"] for row in rows)
            full = sum(row["listing_tokens"] for row in rows)
            cells = [family, str(len(rows)), f"{full / total_input * 100:.1f}%"]
            for rule in RULES:
                if rule == "full":
                    continue
                kept = sum(row[rule] for row in rows)
                cells.append(f"{(full - kept) / total_input * 100:.1f}%")
            lines.append("| " + " | ".join(cells) + " |")

    text = "\n".join(lines) + "\n"
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
