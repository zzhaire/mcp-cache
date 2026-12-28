"""Stratified paired bootstrap over original tasks for Sections 5.2, 5.3 and 5.5."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261116
REPLICATES = 10000


def read(name):
    with (ROOT / "evidence" / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


def resample(keys, single):
    """Match the two historical random-number streams and their iteration order."""
    rng = np.random.default_rng(SEED)
    weights = np.ones((REPLICATES + 1, len(keys)), dtype=np.int64)
    for source in sorted({s for s, _ in keys}):
        cols = [i for i, (s, _) in enumerate(keys) if s == source]
        n = len(cols)
        if single:
            draws = rng.integers(n, size=(REPLICATES, n))
            weights[1:, cols] = (draws[:, :, None] == np.arange(n)).sum(axis=1)
        else:
            weights[1:, cols] = rng.multinomial(n, np.full(n, 1 / n), REPLICATES)
    return weights


def intervals(name, rows, clusters, single=False):
    keys = sorted(set(clusters.values()))
    expected = 30 if single else (29 if name == "ablation" else 98)
    if len(keys) != expected:
        raise ValueError(f"{name}: unexpected number of original tasks")
    index = {key: i for i, key in enumerate(keys)}
    data = defaultdict(lambda: np.zeros((len(keys), 4), dtype=np.int64))
    for r in rows:
        data[r["arm"]][index[clusters[r["case"]]]] += [
            int(r[k]) for k in ("remote", "total", "correct", "asked")
        ]
    weights = resample(keys, single)
    totals = {a: weights @ matrix for a, matrix in data.items()}
    for arm, control in totals.items():
        if arm == "Ours":
            continue
        ours = totals["Ours"]
        if not np.array_equal(ours[:, 3], control[:, 3]):
            raise ValueError("Unaligned denominators")
        if name == "ablation":
            ratios = 100 * (control[:, :2] / ours[:, :2] - 1)
            accuracy = 100 * (control[:, 2] - ours[:, 2]) / ours[:, 3]
        else:
            ratios = 100 * (1 - ours[:, :2] / control[:, :2])
            accuracy = 100 * (ours[:, 2] - control[:, 2]) / control[:, 3]
        for metric, values in zip(
            ("remote_pct", "tokens_pct", "accuracy_pp"),
            (ratios[:, 0], ratios[:, 1], accuracy),
        ):
            lo, hi = np.percentile(values[1:], [2.5, 97.5])
            yield (name, arm, metric, values[0], lo, hi)


def results():
    for suite in ("main", "ablation"):
        manifest = json.loads((ROOT / "experiments" / (suite + ".json")).read_text())
        clusters = {
            c["case_id"]: (c["source_dataset"], str(c["source_task_id"]))
            for c in manifest["cases"]
        }
        yield from intervals(suite, read(suite), clusters)
    rows = read("generalization")
    for setting in sorted({x["group"] for x in rows}):
        part = [x for x in rows if x["group"] == setting]
        clusters = {x["case"]: (x["source"], x["case"]) for x in part}
        yield from intervals(setting, part, clusters, single=True)


if __name__ == "__main__":
    writer = csv.writer(sys.stdout)
    writer.writerow(["suite", "arm", "metric", "estimate", "lower", "upper"])
    writer.writerows(results())
