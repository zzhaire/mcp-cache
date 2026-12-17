"""Post-run scan of declared query capabilities, including tools introduced later.
This is deliberately generous: a declared dependency need not be in a result.
"""

from collections import Counter
from pathlib import Path
import sys
from report28 import CORE, read, write
from exp_core.lab.domains import make_world
from trial16 import check


def run(out):
    rows = []
    for part in CORE:
        trace = read(out / f"base-{part}-wire.csv")
        for suite, k, t in check.cases(part):
            if suite == "probe":
                continue
            paid = [r for r in trace if r["case"] == k]
            assert paid
            uses = Counter(
                r["tool"] for r in paid if not r["failure"] and r["kind"] == "read"
            )
            world = make_world(t)
            specs = {**world.base_tools, **world.later_tools}
            # Restrict the conclusion to the bank & store vocabulary. Rebuilt
            # applications may declare a generic state resource for many APIs.
            targets = {
                n: tuple(s["reads"])
                for n, s in specs.items()
                if n in uses and s["app"] in {"shop", "bank"} and s["kind"] == "read"
            }
            providers = {
                n: {
                    m
                    for m, s in specs.items()
                    if s["kind"] == "read" and set(paths).intersection(s["reads"])
                }
                for n, paths in targets.items()
            }
            for n, providers_n in providers.items():
                paths = targets[n]
                assert len(paths) == 1 and n in providers_n
                multiple = [
                    m
                    for m in providers_n
                    if any(
                        v.get("type") == "array"
                        for v in specs[m]["parameters"].values()
                    )
                ]
                cross = [
                    m
                    for m in providers_n
                    if any(
                        o != n and paths != targets[o] and m in alternatives
                        for o, alternatives in providers.items()
                    )
                ]
                rows.append(
                    dict(
                        case=k,
                        query=n,
                        calls=uses[n],
                        path=paths[0],
                        all_readers=" ".join(sorted(providers_n)),
                        array_inputs=len(multiple),
                        other_paths=len(cross),
                    )
                )
    write(out / "coverage.csv", rows)
    for key in ["calls", "array_inputs", "other_paths"]:
        print(key, sum(int(r[key]) for r in rows))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
