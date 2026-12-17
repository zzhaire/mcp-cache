"""Target changes on the unchanged local AppWorld endpoint. The planner computes the write ID."""

from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
import subprocess, sys
from trial21 import adapt, check, final19, ONE, LIB
from top21 import PLAY

original = check.cases


def make(when):
    source = next(t for s, k, t in original("transfer") if "gain_pipeline" in k)
    t = {
        k: deepcopy(source[k]) for k in ("domain", "source", "apps", "initial", "email")
    }
    gold = deepcopy(source["gold"][:1])
    asked = [
        c["arguments"]["song_id"]
        for st in gold[0]["steps"]
        for c in st
        if c["name"] == ONE
    ]
    event = dict(
        kind="add",
        app="spotify",
        model="Song",
        where=dict(id=asked[-1]),
        field="play_count",
        value=5000,
    )
    if when == "early":
        event.update(at_turn=0)
    elif when == "page":
        event.update(after_call=dict(tool=LIB, nth=9))
    elif when == "first":
        event.update(after_call=dict(tool=ONE, nth=1))
    else:
        event.update(after_call=dict(tool=ONE, nth=len(asked) - 1))
    writes = [
        dict(tool=c["name"], arguments=deepcopy(c["arguments"]))
        for st in gold[0]["steps"]
        for c in st
        if c["name"] in (PLAY, "supervisor__complete_task")
    ]
    assert writes[0]["arguments"]["song_id"] != asked[-1]
    writes[0]["arguments"]["song_id"] = asked[-1]
    t.update(
        id="winner-" + when,
        family="diagnostic",
        turns=source["turns"][:1],
        gold=gold,
        events=[event],
        faults=[],
        expected=dict(answers=[], write_log=writes),
    )
    return t


def run(mode, out):
    launch = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for selected in ("early", "page", "first", "last"):
            t = make(selected)
            yield "spot", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", selected, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-win.csv"),
    ):
        final19.main("win", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        run(sys.argv[1], Path(sys.argv[2]))
