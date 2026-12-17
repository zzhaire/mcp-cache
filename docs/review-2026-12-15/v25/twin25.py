"""Offline matched twins. Real tasks stay untouched. The planner never receives event data."""

from pathlib import Path
from copy import deepcopy
from collections import Counter
from unittest.mock import patch
import sys, json
from stress25 import Session, Router, pressure24, check, write, ITEM, LIST, ACCOUNTS
from causal23 import replay, flatten, event
from need24 import trace
from exp_core.lab import harness


def execute(t, mode):
    worlds = []
    init = harness.Backend.__init__

    def watch(b, *a, **kw):
        init(b, *a, **kw)
        worlds.append(b.world)

    with (
        patch.object(harness.Backend, "__init__", watch),
        patch.object(pressure24, "Stage", Router),
        patch.object(pressure24, "Roster", Session),
    ):
        result, c = pressure24.attempt(deepcopy(t), mode)
    return worlds[0], result


def counts(run):
    return Counter(c["name"] for _, c in flatten(run))


def search(t, base, key, n, current):
    # Bind an event to a completion reached on the reference path, absent on the shorter path.
    ops = flatten(base)
    pos = [j for j, (_, c) in enumerate(ops) if c["name"] == key]
    for m in range(n + 1, len(pos) + 1):
        for j in range(pos[m - 1] + 1, len(ops)):
            idx, c = ops[j]
            if c["error"] or not (e := event(c["name"], c)):
                continue
            e["after_call"] = dict(tool=key, nth=m)
            alt = deepcopy(t)
            alt.setdefault("events", []).append(e)
            try:
                w, changed = replay(alt)
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if not any(e.items() <= x.items() for x in w.applied_events):
                continue
            if (
                changed["answers"][idx] == base["answers"][idx]
                or changed["writes"] != base["writes"]
                or changed["fault_hits"] != base["fault_hits"]
            ):
                continue
            if changed["oracle"].get("overlay", {}).get("verdict") != "pass":
                continue
            if (
                w.oracle(current["answers"], changed["served"])
                .get("overlay", {})
                .get("verdict")
                != "fail"
            ):
                continue
            return alt, e, idx, changed
    return None


def scan(out, modes):
    rows = []
    for suite, k, t in check.cases("extra"):
        if t.get("parallel") or not t.get("overlay"):
            continue
        w, base = replay(deepcopy(t))
        lengths = counts(base)
        for mode in modes:
            _, current = execute(t, mode)
            assert current["answers"] == base["answers"]
            now = counts(current)
            for name in (ITEM, ACCOUNTS, LIST):
                if lengths[name] == now[name]:
                    continue
                x = search(t, base, name, now[name], current)
                row = dict(
                    mode=mode,
                    case=k,
                    tool=name,
                    original=lengths[name],
                    optimized=now[name],
                    delta=lengths[name] - now[name],
                    witness=0,
                    nth="",
                    target="",
                    turn="",
                    same_path="",
                    own_overlay="",
                )
                if x:
                    alt, e, idx, changed = x
                    world, again = execute(alt, mode)
                    same = all(
                        current[f] == again[f]
                        for f in (
                            "answers",
                            "requests",
                            "writes",
                            "fault_hits",
                            "errors",
                            "final_state",
                        )
                    ) and trace(flatten(current)) == trace(flatten(again))
                    assert same and not any(
                        e.items() <= x.items() for x in world.applied_events
                    )
                    assert changed["answers"][idx] != again["answers"][idx]
                    row.update(
                        witness=1,
                        nth=e["after_call"]["nth"],
                        target=e["kind"],
                        turn=idx,
                        same_path=int(same),
                        own_overlay=int(again["oracle"]["overlay"]["success"]),
                    )
                rows.append(row)
    write(out / "twins.csv", rows)


if __name__ == "__main__":
    scan(Path(sys.argv[1]), sys.argv[2:])
