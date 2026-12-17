"""Test ordering sensitivity. A later set and an earlier add do not commute."""

from pathlib import Path
import sys, subprocess
from unittest.mock import patch
from challenge26 import (
    build,
    check,
    adapt,
    final19,
    FARE,
    FX,
    Work,
    Model,
    pressure24,
    score_row,
    write,
)

KINDS = ["quiet", "set", "add", "reset", "resetfx", "double", "during", "duringfx"]


def fixture(kind, seed=27000):
    t = build("futurefx" if kind.endswith("fx") else "future", seed)
    t["id"] = f"order-{kind}-{seed}"
    e = t["events"].pop()
    current = t["initial"]["TravelAPI"]["credit_card_list"][e["path"][1]]["balance"]
    k = len(t["turns"]) - 1
    if kind not in {"quiet", "set"}:
        t["events"].append(e)
        current += 17
    if kind in {"set", "reset", "resetfx", "double"}:
        v = 31 + (seed % 29)
        add = kind == "double"
        t["events"].append(
            dict(
                kind="add" if add else "set",
                at_turn=k,
                target=e["target"],
                path=e["path"],
                value=v,
            )
        )
        current = current + v if add else v
    if kind.startswith("during"):
        e["after_call"]["nth"] -= 1
        t["events"].append(
            dict(kind="set", at_turn=k, target=e["target"], path=e["path"], value=65)
        )
        current = 65
    t["expected"]["answers"] = [dict(turn=k, contains=[current])]
    return t


def run(mode, out):
    label = None
    launch = subprocess.Popen

    def tasks(p):
        nonlocal label
        for label in KINDS:
            t = fixture(label)
            yield "order", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", label, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", tasks),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-order.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = fixture(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        rows = []
        with (
            patch.object(pressure24, "Stage", Work),
            patch.object(pressure24, "Roster", Model),
        ):
            for seed in range(27000, 27050):
                for kind in KINDS:
                    t = fixture(kind, seed)
                    ref, _ = pressure24.attempt(t, "base")
                    assert score_row(ref)["passed"]
                    for mode in sys.argv[2:]:
                        r, stats = pressure24.attempt(t, mode)
                        rows.append(
                            dict(
                                seed=seed,
                                kind=kind,
                                mode=mode,
                                passed=int(score_row(r)["passed"]),
                                exact=int(ref["answers"] == r["answers"]),
                                state=int(r["final_state"] == ref["final_state"]),
                                before=ref["requests"],
                                after=r["requests"],
                                checked=stats["selected"],
                            )
                        )
        write(Path(sys.argv[1]) / "ordering.csv", rows)
