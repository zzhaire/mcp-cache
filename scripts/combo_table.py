"""Tables for a run of the combined set (``data/main-v3-cases.json``).

Reads the rows a run wrote and prints, paired on the cases both arms finished:

* every arm against ``bare`` - prompt tokens, model rounds, server requests,
  each with a 95% interval from a paired bootstrap (see ``against``), because
  a summed ratio on 33 cases says nothing on its own about how much of it is
  run-to-run spread;
* every ablation arm (``no_m*``, by its results folder name) against ``ours``;
* what the judge says, split so that one part cannot hide another
  (``exp_core.lab.judge.outcome``): the whole run right, the asked values
  answered right, the answers that need a person, and the three severe
  faults kept apart - a write the task needs left out, a non-idempotent
  write applied twice, a value handed over that the server no longer held.
  ``过时`` carries its own denominator: without a delivery check in the run
  a zero there is "never looked at", not "measured zero".

``原任务全对`` (``original_matches_reference``) is the hard original score;
a weak model rarely gets it, which is why the main numbers are the
efficiency ones and this is the floor.

usage: python -m scripts.combo_table results/combo-final2 [--base bare]
"""
import argparse
import collections
import json
import random
from pathlib import Path

from exp_core.lab.judge import outcome
from exp_core.lab.table import original_task

METRICS = (("token", lambda r: (r.get("input_tokens") or 0) + (r.get("output_tokens") or 0)),
           ("轮数", lambda r: r.get("model_calls") or 0),
           ("请求", lambda r: r.get("mcp_requests") or 0))

DRAWS = 2000
SEED = 0


def load(root):
    """``{case_id: {arm: row}}`` over every finished run under ``root``.

    An ablation arm is the same method (``ours``) with one store switched off,
    so its runs land in the same ``ours`` folder. The driver gives each one a
    results root of its own under ``root`` (``no_m1/`` and so on); where that
    extra folder is there, it names the arm.
    """
    root = Path(root)
    rows = collections.defaultdict(dict)
    for path in root.rglob("*.result.json"):
        row = json.loads(path.read_text(encoding="utf-8"))
        parts = path.relative_to(root).parts
        # <run config>/<case>/<arm>/<run>.json, or <label>/<run config>/... .
        arm = parts[0] if len(parts) > 4 else path.parent.name
        rows[row["case_id"]][arm] = row
    return rows


def judged(row):
    """One run's correctness, split; ``original`` is the strict original task."""
    parts = outcome(row.get("oracle"), row.get("stale_hits"), row.get("task_success"))
    overlay = (row.get("oracle") or {}).get("overlay") or {}
    parts["original"] = int(bool(overlay.get("original_matches_reference")))
    return parts


def change(rows, arm, base, cases):
    """``{metric: percent}`` for the summed cost over ``cases``; ``None`` where
    the baseline sums to zero."""
    out = {}
    for name, read in METRICS:
        here = sum(read(rows[c][arm]) for c in cases)
        there = sum(read(rows[c][base]) for c in cases)
        out[name] = (here / there - 1) * 100 if there else None
    return out


def against(rows, arm, base, draws=DRAWS, seed=SEED):
    """``(cases, {metric: (point, low, high)})`` for ``arm`` against ``base``.

    Paired on the cases both arms finished. The interval resamples the
    original public tasks, not the cases: two cases rebuilt from one task
    share its data and are not independent draws. The combined set gives one
    case per task, so here that is case-level resampling; it stays
    task-level for the sets where one task gives several cases.
    """
    common = sorted(c for c in rows if base in rows[c] and arm in rows[c])
    if not common:
        return common, {}
    groups = collections.defaultdict(list)
    for case in common:
        groups[original_task(case)].append(case)
    names = sorted(groups)
    rng = random.Random(seed)
    samples = []
    for _ in range(draws):
        drawn = [case for group in (rng.choice(names) for _ in names)
                 for case in groups[group]]
        samples.append(change(rows, arm, base, drawn))
    point = change(rows, arm, base, common)
    out = {}
    for name, _ in METRICS:
        values = sorted(s[name] for s in samples if s[name] is not None)
        if point[name] is None or not values:
            out[name] = None
            continue
        out[name] = (point[name], values[int(0.025 * len(values))],
                     values[max(0, int(0.975 * len(values)) - 1)])
    return common, out


def cell(value):
    return "—" if value is None else f"{value[0]:+.1f}% [{value[1]:+.1f}%, {value[2]:+.1f}%]"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--base", default="bare")
    parser.add_argument("--draws", type=int, default=DRAWS)
    args = parser.parse_args(argv)
    rows = load(args.root)
    if not rows:
        raise SystemExit(f"no finished runs under {args.root}")
    arms = sorted({a for case in rows.values() for a in case})
    print(f"{args.root}：{len(rows)} 例，臂 {', '.join(arms)}\n")
    print(f"{'臂':<12}{'例':>4}{'token':>13}{'轮数':>8}{'请求':>7}"
          f"{'全部做对':>10}{'答对':>9}{'待核':>7}{'漏写':>7}{'重复写':>8}"
          f"{'过时':>9}{'原任务全对':>11}")
    for arm in arms:
        done = [c for c in rows if arm in rows[c]]
        marks = [judged(rows[c][arm]) for c in done]
        total = lambda key: sum(m[key] for m in marks)  # noqa: E731
        print(f"{arm:<12}{len(done):>4}"
              f"{sum(METRICS[0][1](rows[c][arm]) for c in done):>13,}"
              f"{sum(METRICS[1][1](rows[c][arm]) for c in done):>8,}"
              f"{sum(METRICS[2][1](rows[c][arm]) for c in done):>7,}"
              f"{total('passed'):>7}/{len(done)}"
              f"{total('right'):>6}/{total('asked')}"
              f"{total('review'):>7}"
              f"{total('missing'):>7}"
              f"{total('repeated'):>8}"
              f"{total('stale'):>6}/{total('stale_checked')}"
              f"{total('original'):>9}/{len(done)}")
    for base, label in ((args.base, f"相对 {args.base}"), ("ours", "相对 ours（消融）")):
        others = [a for a in arms if a != base and (base != "ours" or a.startswith("no_"))]
        if base not in arms or not others:
            continue
        print(f"\n{label}，同一批例上配对，{args.draws} 次配对 bootstrap 的 95% 区间：")
        print(f"  {'臂':<12}{'例':>4}" + "".join(f"{name:>26}" for name, _ in METRICS))
        for arm in others:
            common, delta = against(rows, arm, base, draws=args.draws)
            if not common:
                continue
            print(f"  {arm:<12}{len(common):>4}"
                  + "".join(f"{cell(delta[name]):>26}" for name, _ in METRICS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
