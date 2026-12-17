"""Separate copies with same-turn revocation between two reads of the account directory."""

from pathlib import Path
from unittest.mock import patch
import sys, subprocess
from trial29 import check, run
from copy import deepcopy

original = check.cases


def fixture(kind):
    t = deepcopy(next(t for _, k, t in original("checks") if k == "lab-contract-drift"))
    t["id"] = "directory-" + kind
    step = dict(name="bank_list_accounts", arguments={})
    steps = t["gold"][0]["steps"]
    steps[1:1] = (
        [[step, deepcopy(step)]] if kind == "batch" else [[step], [deepcopy(step)]]
    )
    t["events"].insert(
        0,
        dict(
            kind="expire_session",
            app="bank",
            after_call=dict(tool="bank_list_accounts", nth=1),
        ),
    )
    return t


def exercise(mode, out):
    launch = subprocess.Popen
    kind = None

    def cases(p):
        nonlocal kind
        for kind in ("batch", "separate"):
            t = fixture(kind)
            yield "directory", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", kind, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        run(mode, "checks", out)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = fixture(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        exercise(sys.argv[1], Path(sys.argv[2]))
