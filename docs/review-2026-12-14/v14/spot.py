"""Local MCP fault fixtures, using the v11 mixed-shop stress generator."""

import sys, subprocess
from pathlib import Path
from unittest.mock import patch
from trial import trial as experiment, check, HERE as ROOT

sys.path.insert(0, str(ROOT.parent / "v11"))
from stress14 import fixture, MODES, SEEDS, bank, BANK


def case(mode):
    if mode in BANK:
        return bank(mode, SEEDS.start)
    if mode != "trigger":
        return fixture(mode, SEEDS.start)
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
    t["id"] = "host-trigger"
    return t


def main(arm, out):
    launch = subprocess.Popen
    chosen = None

    def cases(part):
        nonlocal chosen
        for mode in (*MODES, *BANK, "trigger"):
            chosen = mode
            t = case(mode)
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

        t = case(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        main(sys.argv[1], Path(sys.argv[2]))
