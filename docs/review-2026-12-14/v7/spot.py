"""Cross-check first seeds over normal MCP. Inject fixture data only."""

import sys
import csv
from pathlib import Path
from unittest.mock import patch
import subprocess

from replay import check, run
from sequential_stress import make

PAIRS = (("rare", 61500), ("random_credit", 78100), ("last_revoke", 78100))


def main(folder, arm):
    launch = subprocess.Popen

    def cases(part):
        for mode, seed in PAIRS:
            nonlocal selected
            selected = mode, seed
            task = make(mode, seed)
            yield mode, task["id"], task

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                selected[0],
                str(selected[1]),
                *cmd[3:],
            ]
        return launch(cmd, *a, **kw)

    selected = None
    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        run("spot", arm, folder)
    with (folder / f"spot-{arm}.csv").open() as f:
        for (mode, seed), res in zip(PAIRS, csv.DictReader(f), strict=True):
            with (folder / f"risk-{mode}.csv").open() as s:
                ref = next(
                    r
                    for r in csv.DictReader(s)
                    if int(r["seed"]) == seed and r["arm"] == arm
                )
            for source, target in (
                ("requests", "requests"),
                ("passed", "passed"),
                ("stale", "stale_values"),
                ("revoked", "after_revocation"),
                ("hits", "window_hits"),
            ):
                assert res[target] == ref[source], (
                    mode,
                    arm,
                    target,
                    res[target],
                    ref[source],
                )


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = make(sys.argv[2], int(sys.argv[3]))
        del sys.argv[1:4]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        main(Path(sys.argv[1]), sys.argv[2])
