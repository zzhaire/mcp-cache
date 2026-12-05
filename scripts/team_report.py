"""Paired comparison of real runs on the team case set.

usage: python scripts/team_report.py label=results_dir:method[:preset] ... [--json out.json]

Each arm is ``label=dir[,dir...]:method`` (``:preset`` filters ``scheduler_preset``).
The first arm is the reference of the last table's "vs" columns unless
``--vs`` names others. Ratios are sums of per-case means; intervals are a
bootstrap over cases (4000 resamples, 95%).
"""
import collections
import glob
import json
import random
import statistics as st
import sys

METRICS = (("input_tokens", "token"), ("mcp_requests", "请求"), ("model_calls", "轮数"))


def load(spec):
    label, rest = spec.split("=", 1)
    parts = rest.split(":")
    root, method, preset = parts[0], parts[1], (parts[2] if len(parts) > 2 else None)
    out = collections.defaultdict(list)
    paths = [path for one in root.split(",")
             for path in glob.glob(f"{one}/**/{method}/*.result.json", recursive=True)]
    for path in paths:
        row = json.load(open(path))
        if row.get("status") != "completed":
            continue
        if preset and row.get("scheduler_preset") != preset:
            continue
        overlay = (row.get("oracle") or {}).get("overlay") or {}
        out[row["case_id"]].append({
            "family": row["scenario"], **{key: row[key] for key, _ in METRICS},
            "answers_ok": overlay.get("answers_ok") or 0, "answers": overlay.get("answers") or 0,
            "stale": ((row.get("stale_hits") or {}).get("shadow_stale") or 0)})
    return label, out


def total(arm, cases, key):
    return sum(st.mean(run[key] for run in arm[case]) for case in cases)


def ratio(a, b, cases, key):
    return total(a, cases, key) / total(b, cases, key) - 1


def interval(a, b, cases, key, n=4000):
    rng = random.Random(0)
    values = sorted(ratio(a, b, [rng.choice(cases) for _ in cases], key) for _ in range(n))
    return values[int(0.025 * n)], values[int(0.975 * n)]


def main(argv):
    out_path = argv[argv.index("--json") + 1] if "--json" in argv else None
    vs = argv[argv.index("--vs") + 1].split(",") if "--vs" in argv else None
    specs = [a for a in argv if "=" in a]
    arms = dict(load(spec) for spec in specs)
    labels = list(arms)
    common = sorted(set.intersection(*(set(arm) for arm in arms.values())))
    family = {case: arms[labels[0]][case][0]["family"] for case in common}
    families = sorted(set(family.values()))
    report = {"cases": len(common), "runs": {label: sum(len(arms[label][c]) for c in common)
                                             for label in labels}, "means": {}, "vs": {}}
    print(f"{len(common)} cases in common; runs per arm: {report['runs']}")
    for scope in ["all", *families]:
        cases = [c for c in common if scope == "all" or family[c] == scope]
        print(f"\n[{scope}] {len(cases)} cases   (per case: token 千 / 请求 / 轮数 / 答对)")
        report["means"][scope] = {}
        for label in labels:
            arm = arms[label]
            row = {name: total(arm, cases, key) / len(cases) for key, name in METRICS}
            ok = sum(st.mean(r["answers_ok"] for r in arm[c]) for c in cases)
            asked = sum(st.mean(r["answers"] for r in arm[c]) for c in cases)
            row["答对"] = ok / asked if asked else None
            report["means"][scope][label] = row
            print(f"  {label:14s} {row['token'] / 1e3:7.0f} {row['请求']:6.1f} {row['轮数']:6.1f}"
                  f"   {ok:.0f}/{asked:.0f}")
    refs = vs or labels[:1]
    for ref in refs:
        for label in labels:
            if label == ref:
                continue
            for scope in ["all", *families]:
                cases = [c for c in common if scope == "all" or family[c] == scope]
                cells = {}
                for key, name in METRICS:
                    low, high = interval(arms[label], arms[ref], cases, key)
                    cells[name] = [ratio(arms[label], arms[ref], cases, key), low, high]
                report["vs"].setdefault(f"{label} vs {ref}", {})[scope] = cells
                if scope == "all":
                    print(f"\n{label} vs {ref}: " + "  ".join(
                        f"{name} {v[0]:+.1%} [{v[1]:+.0%}, {v[2]:+.0%}]"
                        for name, v in cells.items()))
                else:
                    print(f"   {scope:14s} " + "  ".join(
                        f"{name} {v[0]:+.0%}" for name, v in cells.items()))
    if out_path:
        json.dump(report, open(out_path, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
