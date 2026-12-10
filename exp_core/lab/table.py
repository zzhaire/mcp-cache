"""The main table: every method against the baseline, per agent.

``./run smoke-table --root results/<run> [--root ...] [--baseline bare] [--out table.md]``

Reads every lab result under the roots (including ``rep<N>`` folders). An
agent is the model a run used. For each agent it takes the cases that every
method, the baseline included, completed; averages the repetitions of a
case; and reports the change of the mean over those cases against the
baseline, in percent. The main metrics come first: tokens, requests sent to
the server, and model calls (rounds in which the model thinks and answers);
time is secondary. The baseline row gives the means themselves.

A method that gives up early spends less and answers less, so the raw change
can reward it. A second table therefore gives the cost per correct answer
(sum of a cost over the sum of answers stated correctly, both over the shared
cases) against the baseline's, beside the raw change, each with a 95%
interval from a paired bootstrap that resamples the original public tasks:
the cases rebuilt from one task share its data and do not count as
independent.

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
import math
import random
import re
from collections import defaultdict
from pathlib import Path

from exp_core.lab.judge import outcome
from exp_core.runner import PROMPT_CACHE_FLOOR

# The main metrics first: what a cache saves. Time is secondary.
METRICS = (("tokens", "token"), ("requests", "请求数"), ("model_calls", "思考轮数"),
           ("time", "时间(s)"))


def reuse_hint(row):
    """Whether this run carried the reuse hint, or ``None`` if it never said.

    The hint is a run-level switch, not a method: ``bare`` with it on is a
    different baseline from ``bare`` without it, and on the 12-10 smoke set the
    hint alone is worth 5.7% of the prompt. Runs since 12-10 also fold it into
    ``run_config_sha256``; older ones only carry it here.
    """
    options = row.get("lab_options")
    if isinstance(options, dict) and options.get("reuse_hint") is not None:
        return bool(options["reuse_hint"])
    return None if row.get("reuse_hint") is None else bool(row["reuse_hint"])


def hint_suffix(row, hint_split=()):
    """``[+hint]``/``[-hint]`` when this method ran both ways, else ``''``.

    Only a method that appears with the hint both on and off is split, so a
    suite that ran one way keeps its plain name and old tables still read the
    same. Without this, ``bare`` with the hint and ``bare`` without it land in
    one method and the repetition average makes the baseline the mean of two
    different denominators -- which is what the 12-10 ``v4-arms`` table did
    (9 cases, 18 runs on one "bare" row).
    """
    if row["method"] not in hint_split:
        return ""
    return "[+hint]" if reuse_hint(row) else "[-hint]"


def resolve_baseline(methods, baseline):
    """The baseline's real name once the hint split has renamed it.

    ``--baseline bare`` keeps meaning the no-cache baseline: with the split in
    force that row is ``bare[-hint]``, the arm with nothing at all, which is
    the denominator the paper uses.
    """
    if baseline in methods:
        return baseline
    without = f"{baseline}[-hint]"
    return without if without in methods else baseline


def label(row, ambiguous=(), hint_split=()):
    """The method of a run. Two parameter sets of ours are two methods."""
    if row["method"] != "ours" or not row.get("scheduler_policy_sha256"):
        return row["method"] + hint_suffix(row, hint_split)
    preset = row.get("scheduler_preset") or "custom"
    # Parameters fitted per group of cases (ours/adapt.py) are one method.
    if preset in ambiguous and not preset.endswith("+adapt"):
        return f"ours[{preset}:{row['scheduler_policy_sha256'][:6]}]" + hint_suffix(row, hint_split)
    return f"ours[{preset}]" + hint_suffix(row, hint_split)


COUNTS = ("passed", "right", "asked", "review", "missing", "repeated", "stale",
          "stale_checked")


class MixedCode(ValueError):
    """The roots hold runs of more than one code version."""


def repeat_of(path, root):
    """Which repetition a result file belongs to.

    ``--repeats N`` puts run n under ``<root>/rep<n>``, so the folder names it.
    Roots passed separately are separate repetitions of the whole suite, named
    by the root; both forms end up as one label per repetition.
    """
    rest = Path(path).relative_to(root).parts
    for part in rest:
        if re.fullmatch(r"rep\d+", part):
            return f"{Path(root).name}/{part}"
    return Path(root).name


def load(roots, code=None, allow_mixed=False):
    """``({agent: {method: {case: [run]}}}, errors, versions)`` of the lab runs
    under ``roots``; ``versions`` maps a code hash to its number of runs."""
    rows, errors = [], defaultdict(int)
    for root in roots:
        for path in sorted(glob.glob(f"{root}/**/*.result.json", recursive=True)):
            row = json.loads(Path(path).read_text(encoding="utf-8"))
            if row.get("dataset") != "lab":
                continue
            # Which repetition this run belongs to. ``--repeats N`` writes
            # ``<root>/rep<n>/``; a root of its own counts as one repetition of
            # its own. Kept because the spread *between* repetitions is what
            # says whether a change is reportable at all -- pooling them hides
            # exactly the thing that made the 12-09 related-work numbers
            # unusable (one run of rw_merchant reads -13.7% or +2.1%).
            row["_repeat"] = repeat_of(path, root)
            if row.get("status") != "completed":
                errors[(row.get("model"), row.get("method"))] += 1
                continue
            if row.get("usage_unknown_attempts"):
                # A model attempt whose usage never arrived: this row's token
                # counts are short by however much that attempt cost. Same rule
                # as ours/scientist.py and ours/selection.py.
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
    # A method run with the reuse hint both on and off is two baselines, not
    # one method with two repetitions. Rows that never recorded the hint say
    # nothing either way, so they do not split anything.
    hints = defaultdict(set)
    for row in rows:
        seen = reuse_hint(row)
        if seen is not None:
            hints[row["method"]].add(seen)
    hint_split = {method for method, seen in hints.items() if len(seen) > 1}
    runs = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for row in rows:
        parts = outcome(row.get("oracle"), row.get("stale_hits"), row.get("task_success"))
        runs[row.get("model")][label(row, ambiguous, hint_split)][row["task_id"]].append({
            "repeat": row["_repeat"],
            "time": row.get("active_time_s") or 0.0,
            "tokens": prompt_tokens(row) + (row.get("output_tokens") or 0),
            "requests": row.get("mcp_requests") or 0,
            "model_calls": row.get("model_calls") or 0,
            "exhausted": bool(row.get("budget_exhausted")),
            **parts})
    return runs, errors, dict(versions)


def prompt_tokens(row):
    """The prompt this run actually sent, from the row or rebuilt from it.

    ``input_tokens`` adds misses, cache reads and cache writes at 1:1:1 and
    counts a turn's prompt twice whenever the CLI re-sent it inside the turn,
    so it overstates the prompt by 1.38x-2.13x -- by a factor that depends on
    the arm, which is why it can reorder arms. Runs since 12-10 record
    ``prompt_tokens``; older ones carry everything needed to rebuild it.
    """
    stored = row.get("prompt_tokens")
    if stored is not None:
        return stored
    floor = row.get("prompt_cache_floor") or PROMPT_CACHE_FLOOR
    return ((row.get("input_tokens") or 0) - (row.get("cached_input_tokens") or 0)
            + floor * (row.get("model_calls") or 0))


def _mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def _median(values):
    values = sorted(values)
    if not values:
        return 0.0
    middle = len(values) // 2
    if len(values) % 2:
        return values[middle]
    return (values[middle - 1] + values[middle]) / 2


def _exhausted(runs):
    """A case is censored if any of its repetitions ran out of steps."""
    return any(run.get("exhausted") for run in runs)


def paired_change(mine, theirs, cases, key):
    """The median of this metric's per-case ratio, in percent, or ``None``.

    Not the change of the two means. A mean ratio weights a case by its size,
    so one long case carries the number: on the 12-09 smoke set, dropping the
    largest of 24 cases moved the token change from -9.4% to -4.8%, while the
    paired median barely moved. The pairing is also what makes a case its own
    control, which is the point of running every arm on the same cases.
    """
    ratios = []
    for case in cases:
        other = _mean(run[key] for run in theirs[case])
        if not other:
            continue
        ratios.append(_mean(run[key] for run in mine[case]) / other - 1)
    if not ratios:
        return None
    return _median(ratios) * 100


def comparable(mine, theirs, cases):
    """The cases neither arm was cut off on.

    A run that hit the step budget stopped before the task ended, so what it
    cost is censored and the arm that stopped earlier reads as the cheaper one
    (exp_core.lab.budget). The 12-09 smoke tables kept 30 of 168 such runs,
    which is where "rw_fastmcp spends 5.8% more rounds" came from -- it had 8
    censored cases to the baseline's 5, and the figure goes to 0.0% once they
    go. Correctness keeps every case: not finishing is a real failure, not a
    censored measurement.
    """
    return [case for case in cases
            if not _exhausted(mine[case]) and not _exhausted(theirs[case])]


def split_repeats(methods):
    """``{repetition: {method: {case: [run]}}}``, one entry per repetition."""
    out = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for method, cases in methods.items():
        for case, runs in cases.items():
            for run in runs:
                out[run.get("repeat", "?")][method][case].append(run)
    return {tag: {m: dict(c) for m, c in methods.items()} for tag, methods in out.items()}


def repeat_spread(methods, baseline, arm, key):
    """``(spread, [change per repetition])`` of this arm's change, in percent.

    The spread between repetitions of the same suite is the yardstick a change
    has to clear. On 12-09 it was not computed, and four related-work arms were
    reported from one repetition each at changes of 5-10% while their own
    spread was 9-16 points: ``rw_merchant`` read -13.7% in one repetition and
    +2.1% in the next, same cases, same config, same budget, same policies.
    """
    per = []
    for tag, repeat in sorted(split_repeats(methods).items()):
        if arm not in repeat or baseline not in repeat:
            continue
        shared = sorted(set(repeat[arm]) & set(repeat[baseline]))
        priced = comparable(repeat[arm], repeat[baseline], shared)
        change = paired_change(repeat[arm], repeat[baseline], priced, key)
        if change is not None:
            per.append((tag, change))
    values = [value for _, value in per]
    return (max(values) - min(values) if len(values) > 1 else None), per


def reportable(effect, spread):
    """Whether a change clears the spread between repetitions of its own suite.

    ``None`` means undecidable: one repetition says nothing about its own
    stability, so a change measured once is never "reportable" here -- it is
    unverified. That is the distinction the 12-09 tables did not draw.
    """
    if effect is None:
        return None
    if spread is None:
        return None
    return abs(effect) > spread


def compare(methods, baseline):
    """``[record]`` for one agent: the baseline first, then every other method,
    all on the same cases: those that every method (baseline included)
    completed at least once. Without a baseline each method keeps its own.

    The baseline row carries the means themselves; every other row carries the
    paired change against the baseline, on the cases neither arm was cut off
    on. Both case counts are reported, because they differ.
    """
    records = []
    baseline = resolve_baseline(methods, baseline)
    base = methods.get(baseline)
    common = set.intersection(*(set(cases) for cases in methods.values()))
    for name in sorted(methods, key=lambda n: (n != baseline, n)):
        cases = methods[name]
        shared = sorted(common) if base else sorted(cases)
        priced = comparable(cases, base, shared) if base else shared
        record = {"method": name, "cases": len(shared), "priced_cases": len(priced),
                  "runs": sum(len(cases[c]) for c in shared),
                  "exhausted": sum(1 for c in shared if _exhausted(cases[c])),
                  **{key: sum(r[key] for c in shared for r in cases[c]) for key in COUNTS}}
        for key, _ in METRICS:
            record[key] = _mean(_mean(r[key] for r in cases[c]) for c in priced or shared)
            if base and name != baseline:
                effect = paired_change(cases, base, priced, key)
                spread, per = repeat_spread(methods, baseline, name, key)
                record[key + "_pct"] = effect
                record[key + "_spread"] = spread
                record[key + "_per_repeat"] = per
                record[key + "_ok"] = reportable(effect, spread)
        record["repeats"] = len({run.get("repeat") for c in shared for run in cases[c]})
        records.append(record)
    return records


PER_CORRECT = ("tokens", "requests", "model_calls")


def original_task(case):
    """The public task a rebuilt case comes from (``recon-<dataset>-<task>-<family>``);
    any other case stands for itself."""
    match = re.match(r"(recon-[a-z0-9]+-[^-]+)-", case)
    return match.group(1) if match else case


def _change(mine, theirs, cases, per_correct):
    """The change of a cost over ``cases``: paired per case, or -- for the cost
    per correct answer, which is a ratio of two sums by definition -- summed.
    ``None`` where it is undefined.
    """
    def total(table, key):
        return sum(table[case][key] for case in cases)

    out = {}
    for key in PER_CORRECT:
        if not per_correct:
            ratios = [mine[case][key] / theirs[case][key] - 1
                      for case in cases if theirs[case][key]]
            out[key] = _median(ratios) if ratios else None
            continue
        a, b = total(mine, key), total(theirs, key)
        right_a, right_b = total(mine, "right"), total(theirs, "right")
        if not (right_a and right_b):
            out[key] = None
            continue
        a, b = a / right_a, b / right_b
        out[key] = a / b - 1 if b else None
    return out


def distinct_resamples(tasks):
    """How many different bootstrap samples ``tasks`` groups can produce.

    Drawing n groups with replacement gives C(2n-1, n) distinct multisets: 462
    for n=6. An interval taken from that few can only land on a few hundred
    values, so an endpoint near zero says nothing about significance -- the
    12-09 report read a -0.110% upper bound as "the interval misses zero for
    the first time" when it was the quantisation step.
    """
    return math.comb(2 * tasks - 1, tasks) if tasks > 0 else 0


def sign_test(wins, losses):
    """Two-sided sign-test p for ``wins`` of ``wins + losses`` decided pairs.

    Reported per original task, because that is the independent unit and the
    statistic survives there: with 6 tasks the smallest p it can return is
    0.031, which is the most a single repetition can ever show.
    """
    decided = wins + losses
    if not decided:
        return None
    extreme = max(wins, losses)
    tail = sum(math.comb(decided, k) for k in range(extreme, decided + 1))
    return min(1.0, 2 * tail / 2 ** decided)


def cost_per_correct(methods, baseline, draws=2000, seed=0):
    """``[record]`` for one agent: for every method but the baseline, the raw
    change and the change of the cost per correct answer, each as
    ``(point, low, high)`` in percent, the interval from a paired bootstrap
    over original tasks.

    Costs are compared on the cases neither arm was cut off on; the answer
    counts behind the cost per correct answer keep every shared case. The
    record also carries the original-task count, how many distinct samples
    that many groups can give, and a per-task sign test, so a reader can see
    when the interval is finer than the data supports.
    """
    if baseline not in methods:
        return []
    shared = sorted(set.intersection(*(set(cases) for cases in methods.values())))

    def averaged(cases, over):
        return {case: {key: _mean(r[key] for r in cases[case])
                       for key in PER_CORRECT + ("right",)} for case in over}

    records = []
    for name in sorted(n for n in methods if n != baseline):
        common = comparable(methods[name], methods[baseline], shared)
        groups = defaultdict(list)
        for case in common:
            groups[original_task(case)].append(case)
        names = sorted(groups)
        base = averaged(methods[baseline], common)
        mine = averaged(methods[name], common)
        rng = random.Random(seed)
        samples = []
        for _ in range(draws):
            cases = [case for group in (rng.choice(names) for _ in names)
                     for case in groups[group]]
            samples.append((_change(mine, base, cases, False),
                            _change(mine, base, cases, True)))
        record = {"method": name, "cases": len(common), "censored": len(shared) - len(common),
                  "tasks": len(names), "distinct_resamples": distinct_resamples(len(names)),
                  "right": sum(mine[c]["right"] for c in common),
                  "base_right": sum(base[c]["right"] for c in common)}
        for key in PER_CORRECT:
            wins = losses = 0
            for task in names:
                cheaper = sum(1 for case in groups[task]
                              if mine[case][key] < base[case][key])
                dearer = sum(1 for case in groups[task]
                             if mine[case][key] > base[case][key])
                wins += cheaper > dearer
                losses += dearer > cheaper
            record[f"{key}_tasks"] = (wins, losses, len(names))
            record[f"{key}_sign_p"] = sign_test(wins, losses)
        for view, index in (("raw", 0), ("per_correct", 1)):
            point = _change(mine, base, common, index == 1)
            for key in PER_CORRECT:
                drawn = sorted(s[index][key] for s in samples if s[index][key] is not None)
                if point[key] is None or not drawn:
                    record[f"{key}_{view}"] = None
                    continue
                low = drawn[int(0.025 * len(drawn))]
                high = drawn[max(0, int(0.975 * len(drawn)) - 1)]
                record[f"{key}_{view}"] = tuple(100 * v for v in (point[key], low, high))
        records.append(record)
    return records


def _interval(value):
    return "—" if value is None else f"{value[0]:+.1f}% [{value[1]:+.1f}%, {value[2]:+.1f}%]"


def _tasks_cell(record, key):
    wins, losses, total = record[f"{key}_tasks"]
    p = record[f"{key}_sign_p"]
    return f"{wins}/{losses}（{total}），p={'—' if p is None else f'{p:.3f}'}"


# How a change is marked against the spread between repetitions of its suite.
MARKS = {True: "", False: " ⚠", None: " ?"}


def _cell(record, key, baseline):
    """The baseline's own mean, or another arm's change with its verdict.

    ``⚠`` the change does not clear the spread between repetitions of this
    suite; ``?`` there is only one repetition, so the change is unverified.
    """
    if record["method"] == baseline or key + "_pct" not in record:
        value = record[key]
        return f"{value:,.0f}" if value >= 100 else f"{value:.1f}"
    pct = record[key + "_pct"]
    if pct is None:
        return "—"
    spread = record.get(key + "_spread")
    cell = f"{pct:+.0f}%{MARKS[record.get(key + '_ok')]}"
    return cell if spread is None else f"{cell}（±{spread:.0f}）"


def render(runs, errors, baseline="bare", versions=None):
    lines = ["| Agent | 方法 | case 数 | 计价 case | 截断 | 重复 | 运行数 | "
             + " | ".join(name for _, name in METRICS)
             + " | 全部做对 | 答对 | 漏写 | 重复写 | 过时 | 待复核 |",
             "|---|---|---|---|---|---|---|" + "---|" * len(METRICS)
             + "---|---|---|---|---|---|"]
    baseline = resolve_baseline(
        {method for agent in runs for method in runs[agent]}, baseline)
    for agent in sorted(runs, key=str):
        for record in compare(runs[agent], baseline):
            lines.append(
                f"| {agent} | {record['method']} | {record['cases']} | "
                f"{record['priced_cases']} | {record['exhausted']} | "
                f"{record['repeats']} | {record['runs']} | "
                + " | ".join(_cell(record, key, baseline) for key, _ in METRICS)
                + f" | {record['passed']}/{record['runs']} | {record['right']}/{record['asked']}"
                f" | {record['missing']} | {record['repeated']}"
                f" | {record['stale']}/{record['stale_checked']} | {record['review']} |")
    lines.append("")
    lines.append(f"基线（{baseline}）一行是各项的平均值；其余各行是**逐例配对比值的中位数**相对基线的"
                 f"变化，负数表示更少。不是两个平均值相除——那种算法按 case 大小加权，"
                 f"一条长 case 就能带动整个数字。"
                 f"同一个 Agent 的所有方法都只在每个方法都跑完的 case 上比较；"
                 f"同一条 case 的多次运行先取平均。"
                 f"主指标是 token、请求数和思考轮数（模型被调用的次数）；时间是次要指标。")
    lines.append("token 指**实际发出的提示词**加输出（`prompt_tokens`）。不是 `input_tokens`："
                 "那个字段把未命中、缓存读、缓存写按 1:1:1 相加，而 CLI 在同一轮里重发整份提示时"
                 "这一轮的提示会被计两遍，整体虚高 1.38–2.13 倍，且倍率与臂相关。")
    lines.append("每格「±」后面是**这条臂在本套件各次重复之间的摆动**。"
                 "`⚠` = 效应没有超过自己的摆动，这个数不能报；`?` = 只跑了 1 次重复，"
                 "摆动未知，这个数**未经验证**（单次重复说明不了自身的稳定性）。"
                 "12-09 就是在 `?` 的状态下报了四条相关工作的 token 和轮数，"
                 "后来量出它们的摆动是 9–16 个点，而报的效应只有 5–10%。")
    lines.append("「计价 case」是两条臂都没有触到步数预算的 case 数，三个主指标只在这些 case 上比；"
                 "「截断」是该方法自己触顶的 case 数。触顶的运行在任务没做完时就停了，花费被截上限，"
                 "先停的那条臂会显得更省。正确性各列仍然用全部 case：没做完是真的失败，不是测量被截断。")
    lines.append("全部做对：问题都答对、该做的写都做了、没有重复写、没有给过时数据、没有待复核的回答。"
                 "答对按问到的值计数；漏写、重复写按运行计数；过时是出错的运行数 / 有检查的运行数。"
                 "改编自公开数据集的 case，漏写是和原任务的参考解比，只看每个写工具的次数，不看参数。")
    names = [name for key, name in METRICS if key in PER_CORRECT]
    lines.append("")
    lines.append("| Agent | 方法 | 计价 case | 原任务数 | 答对（方法/基线） | "
                 + " | ".join(names) + " | " + " | ".join(f"每答对{n}" for n in names)
                 + " | " + " | ".join(f"{n}按任务" for n in names) + " |")
    lines.append("|---|---|---|---|---|" + "---|" * (3 * len(names)))
    small = []
    for agent in sorted(runs, key=str):
        for record in cost_per_correct(runs[agent], baseline):
            lines.append(
                f"| {agent} | {record['method']} | {record['cases']} | {record['tasks']} | "
                f"{record['right']:.1f}/{record['base_right']:.1f} | "
                + " | ".join(_interval(record[f"{key}_raw"]) for key in PER_CORRECT) + " | "
                + " | ".join(_interval(record[f"{key}_per_correct"]) for key in PER_CORRECT)
                + " | " + " | ".join(_tasks_cell(record, key) for key in PER_CORRECT) + " |")
            if record["tasks"] and record["distinct_resamples"] < 10000:
                small.append((record["tasks"], record["distinct_resamples"]))
    lines.append("")
    lines.append("第二张表：前三列是相对基线的原始变化（同第一张表），中间三列是每答对一个问到的值所花的"
                 "成本（总成本 / 答对总数）相对基线的变化，负数表示更省。答对少的方法原始成本也会低，"
                 "每答对成本把这部分扣回来。方括号是 95% 区间：按原公开任务成组重抽样的配对 bootstrap"
                 "（同一原任务改编出的 case 一起抽），2000 次，种子固定。")
    lines.append("最后三列是**按原任务的符号检验**：「省/费（任务数），p」。"
                 "同一原任务改编出的 case 共用世界状态和参考解，不是独立观测，所以原任务数才是"
                 "有效样本量。这一列不依赖任何估计量，是区间不可信时还能看的东西。")
    if small:
        tasks, distinct = min(small)
        lines.append(f"**区间精度警告**：上表最少的那一行只剩 {tasks} 个原任务"
                     f"（截断会整条原任务地剔除），有放回重抽只有 {distinct} 种不同样本，"
                     f"区间端点只能落在很少的取值上。端点靠近 0 不说明显著——那是量化步长。"
                     f"{tasks} 个任务上符号检验能给出的最小双尾 p 是 "
                     f"{sign_test(tasks, 0):.3f}，这就是重复 1 次时的上限；要收窄区间得"
                     f"**增加原任务个数**，不是给每个任务多加场景。")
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
