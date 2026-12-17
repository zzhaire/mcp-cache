"""Full MCP checks on separate local fixtures. No changes to source tasks."""

import subprocess, sys
from pathlib import Path
from unittest.mock import patch
from trial16 import run, check
from stress16 import task
from exp_core.lab.domains.appworld import AppWorldDomain
from group import ONE

original = check.cases


def make(mode):
    if mode.startswith("short_"):
        t = task(mode, 38101)
        t["id"] = "spot-" + mode
        return t
    sample = next(t for _, k, t in original("transfer") if "gain_pipeline" in k)
    t = {k: sample[k] for k in ("domain", "source", "apps", "initial", "email")}
    env = AppWorldDomain(sample)
    event = dict(
        kind="add",
        app="spotify",
        model="Song",
        where=dict(id=2),
        field="play_count",
        value=77,
    )
    if mode == "during":
        event["after_call"] = dict(tool=ONE, nth=1)
    else:
        event["at_turn"] = 0
    before = env.call(ONE, dict(song_id=1))["play_count"]
    env.apply(event)
    after = env.call(ONE, dict(song_id=2))["play_count"]
    calls = [
        dict(name=ONE, arguments=dict(song_id=i), **{"as": key})
        for i, key in [(1, "a"), (2, "b")]
    ]
    t.update(
        family="diagnostic",
        id="spot-" + mode,
        turns=["Tell me the play counts for songs 1 and 2."],
        gold=[
            dict(steps=[calls], answer="first {a[play_count]}; second {b[play_count]}")
        ],
        faults=[],
        events=[event],
        expected=dict(
            answers=[
                dict(
                    turn=0,
                    contains=[before, after],
                    labels={str(before): "first", str(after): "second"},
                )
            ],
            write_log=[],
        ),
    )
    return t


def main(arm, out):
    launch = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for m in (
            "short_mixed",
            "short_bank_mixed",
            "short_owners",
            "before",
            "during",
        ):
            selected = m
            t = make(m)
            yield "spot", t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                selected,
                *cmd[3:],
            ]
        return launch(cmd, *a, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        run("spot", arm, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        main(sys.argv[1], Path(sys.argv[2]))
