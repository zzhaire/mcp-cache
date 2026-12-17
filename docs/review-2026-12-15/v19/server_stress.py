"""Repeat the full MCP comparison with the original scheduler's preview limit."""

import subprocess, sys
from pathlib import Path
from unittest.mock import patch
from pressure19 import fixture, MODES
from preserve import check, local, compare


def run(out, shard, strict=False):
    raw = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for mode in MODES:
            for seed in range(71400 + shard, 71410, 5):
                selected = [mode, str(seed)]
                t = fixture(mode, seed)
                yield "spot", t["id"], t

    def launch(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                *selected,
                *cmd[3:],
            ]
        return raw(cmd, *a, **kw)

    dest = out / "normal"
    dest.mkdir(exist_ok=True)
    part = f"normal{shard}"
    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", launch),
        patch.object(check, "client_policy", local.policy),
    ):
        if strict:
            from trial16 import run as baseline

            return baseline(part, "strict", out / "baseline")
        check.run(part, "receipts", dest)
        compare(part, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], int(sys.argv[3]))
        del sys.argv[1:4]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        run(Path(sys.argv[1]), int(sys.argv[2]), "--strict" in sys.argv)
