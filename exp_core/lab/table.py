"""The main table: every method against the baseline, per agent.

``./run smoke-table --root results/<run> [--root ...] [--baseline bare] [--out table.md]``

Reads every lab result under the roots (including ``rep<N>`` folders). An
agent is the model a run used. For each agent it takes the cases that every
method, the baseline included, completed; averages the repetitions of a
case; and reports the change of the mean over those cases against the
baseline, in percent: time, tokens, requests sent to the server, and model
calls. The baseline row gives the means themselves.

Correctness is split so that one part cannot hide another (see
``exp_core.lab.judge.outcome``): "passed" runs did everything right;
"answered" counts asked values stated correctly; "missing write" counts runs
that left out a write the task needs (the transfer never made); "repeated
write" counts runs that applied one write more often than the reference; and
"stale" counts runs in which the host handed over a value the server no
longer held, out of the runs that had a check for it. An answer that needs a
person is counted under "review", never as right.

All runs in one table must come from one version of the code
(``code_sha256``): a method run on old code against a baseline run on new
code says nothing. Pick one with ``--code <prefix>``, or pass
``--allow-mixed-code`` to list the versions under the table instead.
"""
import argparse
import glob
import json
import re
from collections import defaultdict
from pathlib import Path

from exp_core.lab.judge import outcome

METRICS = (("time", "时间(s)"), ("tokens", "token"), ("requests", "请求数"),
           ("model_calls", "模型轮数"))


def label(row, ambiguous=()):
    """The method of a run. Two parameter sets of ours are two methods."""
    if row["method"] != "ours" or not row.get("scheduler_policy_sha256"):
        return row["method"]
    preset = row.get("scheduler_preset") or "custom"
    # Parameters fitted per group of cases (ours/adapt.py) are one method.
    if preset in ambiguous and not preset.endswith("+adapt"):
        return f"ours[{preset}:{row['scheduler_policy_sha256'][:6]}]"
    return f"ours[{preset}]"


COUNTS = ("passed", "right", "asked", "review", "missing", "repeated", "stale",
          "stale_checked")


class MixedCode(ValueError):
    """The roots hold runs of more than one code version."""


def load(roots, code=None, allow_mixed=False):
    """``({agent: {method: {case: [run]}}}, errors, versions)`` of the lab runs
    under ``roots``; ``versions`` maps a code hash to its number of runs."""
    rows, errors = [], defaultdict(int)
    for root in roots:
        for path in sorted(glob.glob(f"{root}/**/*.result.json", recursive=True)):
            row = json.loads(Path(path).read_text(encoding="utf-8"))
            if row.get("dataset") != "lab":
                continue
            if row.get("status") != "completed":
                errors[(row.get("model"), row.get("method"))] += 1
                continue
            if code and not (row.get("code_sha256") or "").startswith(code):
                continue
            rows.append(row)
    versions = defaultdict(int)
    for row in rows:
        versions[row.get("code_sha256") or "unknown"] += 1
    if len(versions) > 1 and not allow_mixed:
        raise MixedCode(
            "runs of more than one code version: " + ", ".join(
                f"{sha[:8]} ({count} runs)" for sha, count in sorted(versions.items()))
            + "; pick one with --code <prefix> or pass --allow-mixed-code")
    # A preset name that stands for several policies (it was edited between
    # runs) is told apart by the policy's hash.
    hashes = defaultdict(set)
    for row in rows:
        if row["method"] == "ours":
            hashes[row.get("scheduler_preset") or "custom"].add(
                row.get("scheduler_policy_sha256"))
    ambiguous = {preset for preset, seen in hashes.items() if len(seen) > 1}
    runs = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for row in rows:
        parts = outcome(row.get("oracle"), row.get("stale_hits"), row.get("task_success"))
        runs[row.get("model")][label(row, ambiguous)][row["task_id"]].append({
            "time": row.get("active_time_s") or 0.0,
            "tokens": (row.get("input_tokens") or 0) + (row.get("output_tokens") or 0),
            "requests": row.get("mcp_requests") or 0,
            "model_calls": row.get("model_calls") or 0,
            **parts})
    return runs, errors, dict(versions)


def _mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def compare(methods, baseline):
    """``[record]`` for one agent: the baseline first, then every other method,
    all on the same cases: those that every method (baseline included)
    completed at least once. Without a baseline each method keeps its own."""
    records = []
    base = methods.get(baseline)
    common = set.intersection(*(set(cases) for cases in methods.values()))
    for name in sorted(methods, key=lambda n: (n != baseline, n)):
        cases = methods[name]
        shared = sorted(common) if base else sorted(cases)
        record = {"method": name, "cases": len(shared),
                  "runs": sum(len(cases[c]) for c in shared),
                  **{key: sum(r[key] for c in shared for r in cases[c]) for key in COUNTS}}
        for key, _ in METRICS:
            mine = _mean(_mean(r[key] for r in cases[c]) for c in shared)
            record[key] = mine
            if base and name != baseline:
                theirs = _mean(_mean(r[key] for r in base[c]) for c in shared)
                record[key + "_pct"] = (mine - theirs) / theirs * 100 if theirs else None
        records.append(record)
    return records


def _cell(record, key, baseline):
    if record["method"] == baseline or key + "_pct" not in record:
        value = record[key]
        return f"{value:,.0f}" if value >= 100 else f"{value:.1f}"
    pct = record[key + "_pct"]
    return "—" if pct is None else f"{pct:+.0f}%"


def render(runs, errors, baseline="bare", versions=None):
    lines = ["| Agent | 方法 | case 数 | 运行数 | " + " | ".join(name for _, name in METRICS)
             + " | 全部做对 | 答对 | 漏写 | 重复写 | 过时 | 待复核 |",
             "|---|---|---|---|" + "---|" * len(METRICS) + "---|---|---|---|---|---|"]
    for agent in sorted(runs, key=str):
        for record in compare(runs[agent], baseline):
            lines.append(
                f"| {agent} | {record['method']} | {record['cases']} | {record['runs']} | "
                + " | ".join(_cell(record, key, baseline) for key, _ in METRICS)
                + f" | {record['passed']}/{record['runs']} | {record['right']}/{record['asked']}"
                f" | {record['missing']} | {record['repeated']}"
                f" | {record['stale']}/{record['stale_checked']} | {record['review']} |")
    lines.append("")
    lines.append(f"基线（{baseline}）一行是各项的平均值；其余各行是平均值相对基线的变化，负数表示更少。"
                 f"同一个 Agent 的所有方法都只在每个方法都跑完的 case 上比较；"
                 f"同一条 case 的多次运行先取平均。")
    lines.append("全部做对：问题都答对、该做的写都做了、没有重复写、没有给过时数据、没有待复核的回答。"
                 "答对按问到的值计数；漏写、重复写按运行计数；过时是出错的运行数 / 有检查的运行数。"
                 "改编自公开数据集的 case，漏写是和原任务的参考解比，只看每个写工具的次数，不看参数。")
    if versions and len(versions) > 1:
        lines.append("注意：这张表混合了多个代码版本：" + "，".join(
            f"{sha[:8]} {count} 次" for sha, count in sorted(versions.items())) + "。")
    if errors:
        lines.append("没有跑完、未计入的运行：" + "，".join(
            f"{agent} / {method} {count} 次" for (agent, method), count in sorted(
                errors.items(), key=str)) + "。")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run smoke-table", description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, action="append", required=True)
    parser.add_argument("--baseline", default="bare")
    parser.add_argument("--out", type=Path, help="also write the table to this file")
    parser.add_argument("--code", help="only runs whose code_sha256 starts with this")
    parser.add_argument("--allow-mixed-code", action="store_true",
                        help="allow runs of several code versions in one table")
    args = parser.parse_args(argv)
    runs, errors, versions = load(args.root, args.code, args.allow_mixed_code)
    if not runs:
        raise ValueError("no completed lab runs under the given roots")
    table = render(runs, errors, args.baseline, versions)
    print(table, end="")
    if args.out:
        args.out.write_text(table, encoding="utf-8")
    return 0
