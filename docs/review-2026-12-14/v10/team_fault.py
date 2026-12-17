"""Separate stress set. Identical team tasks except for one session expiry."""

import sys, subprocess
from pathlib import Path
from unittest.mock import patch
from report import check, measure, write, LIST
from meter import tasks


def fault(task):
    seen = False
    ordinal = 0
    for i, turn in enumerate(task["gold"]):
        names = [c["name"] for b in turn["steps"] for c in b]
        if any(
            n in ("bank_transfer", "shop_place_order", "auth_login", "auth_logout")
            for n in names
        ):
            seen = False
        if LIST in names:
            ordinal += 1
            if seen:
                assert not task["events"]
                return (
                    dict(
                        task,
                        events=[
                            dict(
                                kind="expire_session",
                                app="bank",
                                after_call=dict(tool=LIST, nth=ordinal),
                            )
                        ],
                    ),
                    i,
                )
            seen = True
    return None, None


def run(name, task, arm):
    orig = subprocess.Popen

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--fixture", name, *cmd[3:]]
        return orig(cmd, *a, **kw)

    t, turn = fault(task)
    if t:
        with patch.object(subprocess, "Popen", start):
            return dict(turn=turn, **measure("team-fault", name, t, arm))


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t, _ = fault(tasks()[sys.argv[2]])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        arm = sys.argv[1]
        rows = [r for k, t in tasks().items() if (r := run(k, t, arm))]
        write(Path(sys.argv[2]) / f"fault-{arm}.csv", rows)
