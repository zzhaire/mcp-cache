"""Cross-check the lab harness; also inject events between concurrent readers."""

import sys, subprocess
from pathlib import Path
from unittest.mock import patch
from report import check, measure, write
from report_stress import make, SCENARIOS

PARALLEL = ("quiet", "between", "last_revoke", "last_credit", "mid_credit")


def fixture(mode, parallel):
    t = make(mode, 91001, parallel)
    if mode == "mid_credit":
        # Between readers 1 and 2 in the same closed dispatch group.
        t["events"] = [
            dict(
                after_call=dict(tool="bank_get_balance", nth=5),
                kind="deposit",
                account="checking",
                amount=37,
            )
        ]
        for a in t["expected"]["answers"][1:]:
            a["contains"][0] += 37
            a["labels"][str(a["contains"][0])] = a["labels"].pop("10000")
    return t


def run(mode, parallel, arm):
    orig = subprocess.Popen

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                mode,
                str(int(parallel)),
                *cmd[3:],
            ]
        return orig(cmd, *a, **kw)

    t = fixture(mode, parallel)
    with patch.object(subprocess, "Popen", start):
        return dict(
            mode=mode, **measure("parallel" if parallel else "serial", t["id"], t, arm)
        )


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], bool(int(sys.argv[3])))
        del sys.argv[1:4]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        arm = sys.argv[1]
        rows = []
        if arm in ("live", "wave"):
            for mode in PARALLEL:
                rows.append(run(mode, True, arm))
        if arm != "wave":
            for mode in SCENARIOS:
                rows.append(run(mode, False, arm))
        write(Path(sys.argv[2]) / f"spot-{arm}.csv", rows)
