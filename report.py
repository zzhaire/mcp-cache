"""Recompute the paper's tables from de-identified counters. Standard library only."""

import argparse
import csv
import hashlib
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "evidence"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_files():
    for record in (ROOT / "checksums.sha256").read_text().splitlines():
        fingerprint, file = record.split("  ", 1)
        require(
            hashlib.sha256((ROOT / file).read_bytes()).hexdigest() == fingerprint,
            f"Checksum mismatch: {file}",
        )


def read(name):
    with (DATA / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def group(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)
    return dict(groups)


def total(rows, key):
    return sum(int(x[key]) for x in rows)


def savings(method, control, key):
    return round(100 * (1 - method[key] / control[key]), 4)


def panel(rows, n, items, native=False):
    """Check pairing at case level before computing pooled costs and item accuracy."""
    result = {}
    reference = None
    for arm, part in group(rows, "arm").items():
        counts = {row["case"]: 1 if native else int(row["asked"]) for row in part}
        require(
            len(part) == len(counts) == n and sum(counts.values()) == items,
            f"Wrong panel: {arm}",
        )
        if reference is None:
            reference = counts
        require(reference == counts, f"Unpaired tasks or denominators: {arm}")
        key = "native_pass" if native else "correct"
        for row in part:
            require(
                0 <= int(row[key]) <= counts[row["case"]],
                f"Score out of range: {row['case']}",
            )
            require(
                int(row["inputs"]) + int(row["outputs"]) == int(row["total"]),
                "Token mismatch",
            )
        cost = {k: total(part, k) for k in ("inputs", "outputs", "total", "remote")}
        correct = total(part, key)
        result[arm] = dict(
            n=n,
            **cost,
            correct=correct,
            asked=items,
            accuracy_pct=round(100 * correct / items, 4),
        )
    return result


def contrasts(data, ablation=False):
    ours = data["Ours"]
    diffs = {}
    for arm, control in data.items():
        if arm == "Ours":
            continue
        sign = -1 if ablation else 1
        left, right = (control, ours) if ablation else (ours, control)
        diffs[arm] = dict(
            tokens_pct=sign * savings(left, right, "total"),
            remote_pct=sign * savings(left, right, "remote"),
            accuracy_pp=round(100 * (left["correct"] - right["correct"]) / left["asked"], 4),
        )
    return diffs


def stability():
    rows = read("stability")
    runs = [panel(part, 20, 239) for part in group(rows, "run").values()]
    require(len(runs) == 10, "Expected ten repeats")
    by_case = group(rows, "case")
    require(len(by_case) == 20, "Inconsistent stability tasks")
    both = 0
    for part in by_case.values():
        arms = group(part, "arm")
        both += all(
            sum(
                1 - int(x[k]) / int(y[k])
                for x, y in zip(
                    sorted(arms["Ours"], key=lambda a: a["run"]),
                    sorted(arms["B0"], key=lambda a: a["run"]),
                )
            )
            > 0
            for k in ("total", "remote")
        )
    out = {"both_lower": both}
    for arm in ("B0", "Ours"):
        out[arm] = dict(correct=sum(run[arm]["correct"] for run in runs), asked=2390)
    for key in ("total", "remote"):
        vals = [100 * (1 - run["Ours"][key] / run["B0"][key]) for run in runs]
        out[key] = dict(
            mean_pct=round(statistics.mean(vals), 4),
            sd_pp=round(statistics.stdev(vals), 4),
        )
    return out


def state():
    out = {}
    for arm, part in group(read("state"), "arm").items():
        out[arm] = {}
        for family, rows in group(part, "family").items():
            pairs = group(rows, "pair")
            require(
                all(
                    len(pair) == 2 and {x["branch"] for x in pair} == {"A", "B"}
                    for pair in pairs.values()
                ),
                "Invalid replay pair",
            )
            out[arm][family] = sum(total(pair, "correct_path") == 2 for pair in pairs.values())
        out[arm]["all"] = sum(out[arm].values())
    return out


def stress():
    rows = read("stress")
    all_cases = panel(rows, 84, 2475)
    levels = {}
    defaults = {"tools": "80", "density": "40", "turns": "5"}
    for factor in defaults:
        subset = [
            r for r in rows if all(k == factor or r[k] == v for k, v in defaults.items())
        ]
        levels[factor] = {}
        for value, group_rows in group(subset, factor).items():
            stats = panel(group_rows, 3, total(group_rows, "asked") // 2)
            levels[factor][value] = contrasts(stats)["B0"]
        require(len(levels[factor]) == 10, "Missing stress levels")
    latency = {}
    for ms, part in group(read("latency"), "ms").items():
        times = group(part, "arm")
        require(len(times["B0"]) == len(times["Ours"]) == 3, "Missing timing data")
        mean = {
            arm: statistics.mean(float(x["total_ms"]) for x in obs)
            for arm, obs in times.items()
        }
        latency[ms] = round((mean["B0"] - mean["Ours"]) / 1000, 4)
    return dict(totals=all_cases, levels=levels, seconds_saved=latency)


def report():
    main = panel(read("main"), 294, 3607)
    ablation = panel(read("ablation"), 96, 1222)
    invalidation = {}
    for arm, part in group(read("invalidation"), "arm").items():
        keys = ("stale_read", "stale_reference")
        invalidation[arm] = dict(
            returns=total(part, keys[0]),
            references=total(part, keys[1]),
            cases_with_return=sum(int(x[keys[0]]) > 0 for x in part),
            cases_with_either=sum(any(int(x[k]) for k in keys) for x in part),
        )
    audit = read("disclosure")
    disclosure = {
        k: total(audit, k) for k in ("decisions", "publish_bytes", "catalog_expansion", "M2")
    }
    replay = {}
    checks = {}
    for arm, trials in group(read("checks"), "arm").items():
        require(
            len(trials) == len({(x["case"], x["turn_zero_based"]) for x in trials}) == 29,
            "Incomplete checks",
        )
        checks[arm] = sum(int(r["successful_target_events"]) > 0 for r in trials)
    for arm, part in group(read("reads"), "arm").items():
        require(
            all(int(r["hits"]) + int(r["forwarded"]) == int(r["verified"]) for r in part),
            "Read accounting",
        )
        replay[arm] = dict(
            reads=total(part, "reads"),
            avoidable=total(part, "verified"),
            local=total(part, "hits"),
            forwarded=total(part, "forwarded"),
            avoidable_pct=round(100 * total(part, "verified") / total(part, "reads"), 4),
            target_checks=checks[arm],
        )
    for arm, part in group(read("catalog"), "arm").items():
        replay[arm]["unused_definition_pct"] = round(
            100 * total(part, "uncalled_tokens") / total(part, "definition_tokens"), 4
        )
    generalization = {}
    for config, part in group(read("generalization"), "group").items():
        values = panel(part, 30, 239)
        generalization[config] = dict(
            model=part[0]["model"],
            harness=part[0]["harness"],
            totals=values,
            savings=contrasts(values),
        )
    original = {}
    for sample, part in group(read("original"), "sample").items():
        values = panel(part, 30, 30, native=True)
        original[sample] = dict(totals=values, savings=contrasts(values)["B0"])
    return dict(
        main=main,
        savings=contrasts(main),
        ablation=ablation,
        change_from_full=contrasts(ablation, True),
        invalidation=invalidation,
        disclosure=disclosure,
        replay=replay,
        generalization=generalization,
        stability=stability(),
        state=state(),
        stress=stress(),
        original=original,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print all results as JSON")
    args = parser.parse_args()
    verify_files()
    data = report()
    if args.json:
        print(json.dumps(data, indent=2))
        return
    for section in ("main", "ablation"):
        print(
            f"\n{section.upper():24}  cases      tokens   remote   correct/asked    accuracy"
        )
        for label, v in data[section].items():
            if section == "ablation":
                label = {
                    "NoStateB0": "No State Disclosure",
                    "NoStateDisclosure": "Compact catalog (extra)",
                }.get(label, label)
            print(
                f"{label:24} {v['n']:6} {v['total']:11,} {v['remote']:8,}    "
                f"{v['correct']:5}/{v['asked']:<5}     {v['accuracy_pct']:6.2f}%"
            )
    diff = data["savings"]["B0"]
    print(
        f"\nMain savings vs. B0: {diff['tokens_pct']:.2f}% tokens, {diff['remote_pct']:.2f}% remote requests"
    )
    print("State pairs:", {k: v["all"] for k, v in data["state"].items()})
    print("Use --json for all contrasts, sample definitions and stress levels.")


if __name__ == "__main__":
    main()
