"""Expire a Spotify session between pages in independent copies of the original task."""

import subprocess
from replay import LIB, run, check, Path, sys, patch


def fixture(n, original=check.cases):
    t = next(t for _, k, t in original("transfer") if k.endswith("c901732_2-catalog"))
    return dict(
        t,
        events=[
            *t["events"],
            dict(
                kind="expire_session", app="spotify", after_call=dict(tool=LIB, nth=n)
            ),
        ],
    )


def test(mode, out):
    launch = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for n in (1, 2):
            selected = n
            yield "expiry", f"expiry-{n}", fixture(n)

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                str(selected),
                *cmd[3:],
            ]
        return launch(cmd, *args, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        run("expiry", mode, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = fixture(int(sys.argv[2]))
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        test(sys.argv[1], Path(sys.argv[2]))
