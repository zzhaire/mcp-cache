"""Local MCP fault fixtures, using the v11 mixed-shop stress generator."""

import sys, subprocess
from pathlib import Path
from unittest.mock import patch
from run import experiment, check, ROOT

sys.path.insert(0, str(ROOT.parent / "v11"))
from static_stress import fixture, MODES, SEEDS


def main(arm, out):
    launch = subprocess.Popen
    chosen = None

    def cases(part):
        nonlocal chosen
        for mode in MODES:
            chosen = mode
            t = fixture(mode, SEEDS.start)
            yield mode, t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--fixture", chosen, *cmd[3:]]
        return launch(cmd, *a, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        experiment("spot", arm, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], SEEDS.start)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        main(sys.argv[1], Path(sys.argv[2]))
