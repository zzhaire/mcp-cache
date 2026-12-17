"""Stress missing logical event after a public cache hit. Test copies only."""

import sys, subprocess
from unittest.mock import patch
from run import ROOT, check, experiment, Path

sys.path.insert(0, str(ROOT.parent / "v11"))
from static_stress import fixture, SEEDS


def make():
    t = fixture("quiet", SEEDS.start)
    t["events"] = [
        dict(
            kind="deposit",
            account="checking",
            amount=77,
            after_call=dict(tool="ref_get_rate", nth=2),
        )
    ]
    for rule in t["expected"]["answers"][2:]:
        rule["contains"][2] += 77
    return t


def test(mode, out):
    launch = subprocess.Popen

    def cases(part):
        t = make()
        yield "counterexample", t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--fixture", *cmd[3:]]
        return launch(cmd, *a, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        experiment("trigger", mode, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = make()
        del sys.argv[1]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        test(sys.argv[1], Path(sys.argv[2]))
