"""MCP cross-check using the same stress fixtures. No model or service changes."""

import subprocess, sys
from pathlib import Path
from unittest.mock import patch
from local import check, run
from static_stress import fixture, MODES, SEEDS


def main(arm, out):
    launch = subprocess.Popen

    def cases(part):
        for mode in MODES:
            nonlocal chosen
            chosen = mode
            t = fixture(mode, SEEDS.start)
            yield mode, t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--fixture", chosen, *cmd[3:]]
        return launch(cmd, *a, **kw)

    chosen = None
    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        run("spot", arm, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], SEEDS.start)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        main(sys.argv[1], Path(sys.argv[2]))
