"""Paired scheduler stress, independent of lab events, model, network and clock."""

import csv
import random
from collections import Counter

from check import client_policy, OUTPUT
from exp_core.runtime import AccessFailure
from exp_core.scheduler import Scheduler
from exp_core.scheduler_policy import resolve


def stress(arm, seed, n=1000):
    rng = random.Random(seed)
    stats = Counter()
    runtime = Scheduler(
        resolve(client_policy(arm)["scheduler"]), clock=lambda: 0, seed=seed
    )
    values = [0] * 8
    allowed = [True] * 8
    for i in range(n):
        k = rng.randrange(8)
        if rng.random() < 0.4:
            values[k] += 1
            stats["changes"] += 1
        if rng.random() < 0.25:
            allowed[k] = not allowed[k]
            stats["flips"] += 1

        def fetch():
            stats["backend"] += 1
            if not allowed[k]:
                raise AccessFailure("business_error", outcome="not_executed")
            return values[k]

        # Same task, frozen clock, out-of-band changes between requests. One
        # third fresh IDs, one third shared per key, one third without an ID.
        operation = rng.choice([f"fresh-{i}", f"same-{k}", None])
        spec = dict(
            app="test",
            server="local",
            principal="test",
            reads=[str(k)],
            fresh_class=["slow", "static", "strict", None][k % 4],
        )
        try:
            got = runtime.call(
                "read_value",
                {"key": k},
                fetch,
                readonly=True,
                scope="alice",
                operation_id=operation,
                meta=spec,
            )
        except AccessFailure as exc:
            if exc.code != "business_error":
                raise
            got = None
        stats["attempts"] += 1
        stats["denied"] += int(not allowed[k])
        stats["stale"] += int(allowed[k] and got is not None and got != values[k])
        stats["after_denial"] += int(not allowed[k] and got is not None)
        stats["false_denial"] += int(allowed[k] and got is None)
    return dict(arm=arm, seed=seed, **stats)


if __name__ == "__main__":
    rows = []
    for arm in ("original", "precise"):
        group = [stress(arm, seed) for seed in range(100)]
        rows.extend(group)
        totals = {
            k: sum(r[k] for r in group) for k in group[0] if k not in ("arm", "seed")
        }
        print(arm, totals, flush=True)
        if arm == "precise":
            assert totals["attempts"] == totals["backend"]
            assert (
                totals["stale"] == totals["after_denial"] == totals["false_denial"] == 0
            )
    with (OUTPUT / "pressure.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
