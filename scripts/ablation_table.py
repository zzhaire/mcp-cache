"""The M1-M4 ablation table of a balanced case set (2026-12-09).

Every arm is one results root: the full method and the four runs with one
store switched off (``configs/experiments/exp2-no-m*.json``). Cases are
grouped by the store the case puts to work (``stores`` in the case set), so
the diagonal of the table - switching off the store a case exercises - is
what the ablation claims.

Only the cases every arm completed are compared, repetitions of a case are
averaged first, and the baseline arm's own means are printed. Correctness is
reported beside the cost, never instead of it: a run that gives up early is
cheap.

usage: python scripts/ablation_table.py --set smoke-v2 \
           --arm ours=results/smoke-v2-exp1 --arm no_m1=results/smoke-v2-no-m1 ... \
           [--baseline ours] [--out docs/....md]
"""
import argparse
import glob
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from exp_core.lab.judge import outcome  # noqa: E402
from exp_core.lab.table import prompt_tokens  # noqa: E402

METRICS = (("tokens", "token"), ("requests", "请求数"), ("model_calls", "思考轮数"),
           ("time", "时间(s)"))


def runs_of(root, method=None):
    """``{case: [run]}`` of the completed lab runs under one results root."""
    out, bad = defaultdict(list), 0
    for path in sorted(glob.glob(f"{root}/**/*.result.json", recursive=True)):
        row = json.loads(Path(path).read_text(encoding="utf-8"))
        if row.get("dataset") != "lab":
            continue
        if method and row.get("method") != method:
            continue
        if row.get("status") != "completed" or row.get("usage_unknown_attempts"):
            bad += 1
            continue
        parts = outcome(row.get("oracle"), row.get("stale_hits"), row.get("task_success"))
        out[row["task_id"]].append({
            "time": row.get("active_time_s") or 0.0,
            # The prompt as sent, not input_tokens; see exp_core.lab.table.
            "tokens": prompt_tokens(row) + (row.get("output_tokens") or 0),
            "requests": row.get("mcp_requests") or 0,
            "model_calls": row.get("model_calls") or 0,
            "exhausted": bool(row.get("budget_exhausted")),
            "code": row.get("code_sha256"), **parts})
    return out, bad


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def cell(arm, cases, key):
    return mean(mean(run[key] for run in arm[case]) for case in cases)


def median(values):
    values = sorted(values)
    if not values:
        return None
    middle = len(values) // 2
    return (values[middle] if len(values) % 2
            else (values[middle - 1] + values[middle]) / 2)


def change(arm, base, cases, key):
    """The median of the per-case ratio, not the ratio of two means.

    With six cases per family a single case otherwise sets the number. The
    12-09 diagonals were ratios of sums: switching off M1 read as "token
    -7.2%" there and as +5.1% paired, on the same runs.
    """
    ratios = []
    for case in cases:
        other = mean(run[key] for run in base[case])
        if other:
            ratios.append(mean(run[key] for run in arm[case]) / other - 1)
    return median(ratios)


def priced(arm, base, cases):
    """Cases neither arm was cut off on (exp_core.lab.budget)."""
    return [case for case in cases
            if not any(run.get("exhausted") for run in arm[case])
            and not any(run.get("exhausted") for run in base[case])]


def counts(arm, cases, key):
    return sum(sum(run[key] for run in arm[case]) / len(arm[case]) for case in cases)


def table(arms, baseline, cases, title):
    """One block: the baseline's means, then every arm's paired change.

    Cost is compared on the cases neither that arm nor the baseline was cut
    off on, so the count differs per arm and is printed with it. Correctness
    keeps every case: giving up early is a failure, not censored data.
    """
    lines = [f"**{title}**（{len(cases)} 例）", "",
             "| 臂 | 计价 | " + " | ".join(name for _, name in METRICS)
             + " | 全对 | 答对/问到 | 漏写 | 重复写 | 过时 |", "|---|" + "---:|" * 9]
    base_runs = arms[baseline]
    base = {key: cell(base_runs, cases, key) for key, _ in METRICS}
    for name, arm in arms.items():
        pool = cases if name == baseline else priced(arm, base_runs, cases)
        values = [f"{len(pool)}/{len(cases)}"]
        for key, _ in METRICS:
            if name == baseline:
                value = base[key]
                values.append(f"{value:,.0f}" if key != "time" else f"{value:,.1f}")
                continue
            shift = change(arm, base_runs, pool, key)
            values.append("-" if shift is None else f"{shift:+.1%}")
        right, asked = counts(arm, cases, "right"), counts(arm, cases, "asked")
        values += [f"{counts(arm, cases, 'passed'):.0f}/{len(cases)}",
                   f"{right:.0f}/{asked:.0f}",
                   f"{counts(arm, cases, 'missing'):.0f}",
                   f"{counts(arm, cases, 'repeated'):.0f}",
                   f"{counts(arm, cases, 'stale'):.0f}"]
        lines.append(f"| {name} | " + " | ".join(values) + " |")
    return lines + [""]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", default="smoke-v2")
    parser.add_argument("--arm", action="append", required=True,
                        help="label=results/root (the first one is the baseline)")
    parser.add_argument("--baseline")
    parser.add_argument("--method", default="ours")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--allow-mixed-code", action="store_true",
                        help="compare arms that ran on different code versions. "
                             "Refused by default: an ablation attributes a cost to "
                             "one store being switched off, which it cannot do if "
                             "the host itself changed between the arms")
    args = parser.parse_args(argv)
    cases = json.loads((ROOT / "data" / f"{args.set}-cases.json").read_text())["cases"]
    store = {c["task_id"]: c["stores"][0] for c in cases}
    family = {c["task_id"]: c["scenario"] for c in cases}
    arms, bad, codes = {}, {}, set()
    for item in args.arm:
        name, root = item.split("=", 1)
        arms[name], bad[name] = runs_of(root, args.method)
        codes |= {run["code"] for runs in arms[name].values() for run in runs}
    baseline = args.baseline or next(iter(arms))
    shared = sorted(set.intersection(*(set(arm) for arm in arms.values())) & set(store))
    lines = [f"# {args.set} 上的 M1–M4 消融（{len(shared)} 个共同 case）", "",
             "每个 case 只算它对应那块存储的那一族；只比较所有臂都跑完的 case，"
             "重复先按 case 取平均。基线行是均值本身，其余是相对基线的变化。", ""]
    if len(codes) > 1:
        if not args.allow_mixed_code:
            # An ablation says "switching this store off costs X". Arms on
            # different code versions cannot support that: whatever else
            # changed in the host is inside X. The 12-09 v2 ablation ran this
            # way and the table only footnoted it.
            per_arm = {name: sorted({run["code"][:8] for runs in arm.values()
                                     for run in runs if run["code"]})
                       for name, arm in arms.items()}
            raise SystemExit(
                "消融的各臂不在同一个代码版本上，无法归因：\n"
                + "\n".join(f"  {name}: {', '.join(shas)}"
                             for name, shas in sorted(per_arm.items()))
                + "\n把 ours 基线和各消融臂在同一次快照下跑，或显式传 --allow-mixed-code。")
        lines.append(f"注意：结果来自 {len(codes)} 个代码版本，"
                     + ", ".join(sorted(c[:8] for c in codes if c))
                     + "——各臂的差异里含有代码改动，归因不成立。\n")
    missing = {name: sorted(set(store) - set(arm)) for name, arm in arms.items()}
    lines += table(arms, baseline, shared, "全部")
    for one in sorted({store[c] for c in shared}):
        picked = [c for c in shared if store[c] == one]
        lines += table(arms, baseline, picked,
                       f"{one}（{', '.join(sorted({family[c] for c in picked}))}）")
    for name in arms:
        note = []
        if bad[name]:
            note.append(f"{bad[name]} 次未完成")
        if missing[name]:
            note.append(f"缺 {len(missing[name])} 例")
        if note:
            lines.append(f"- {name}: " + "、".join(note))
    text = "\n".join(lines) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"-> {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
