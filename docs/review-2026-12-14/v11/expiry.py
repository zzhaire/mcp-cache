"""Diagnostic copies only: revoke shop between item reads in the second lookup."""

import sys, subprocess
from local import run, check, patch, Path, ITEM, LIST
from meter import tasks


def inject(t):
    assert not t["events"]
    batches = items = 0
    for g in t["gold"]:
        calls = [c["name"] for step in g["steps"] for c in step]
        if LIST in calls:
            batches += 1
            if batches == 2:
                assert calls.count(ITEM) >= 2
                return dict(
                    t,
                    events=[
                        dict(
                            kind="expire_session",
                            app="shop",
                            after_call=dict(tool=ITEM, nth=items + 1),
                        )
                    ],
                )
        items += calls.count(ITEM)
    return None


def test(arm, out):
    launch = subprocess.Popen
    cases0 = tasks()
    chosen = None

    def cases(part):
        nonlocal chosen
        for k, t in cases0.items():
            edit = inject(t)
            if edit:
                chosen = k
                yield "extra-expiry", k, edit

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--fixture", chosen, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        run("expiry", arm, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = inject(tasks()[sys.argv[2]])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        test(sys.argv[1], Path(sys.argv[2]))
