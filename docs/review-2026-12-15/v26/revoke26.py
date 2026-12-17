"""Independent test: revoke a sign-in at each possible boundary of a warm table."""

from challenge26 import (
    check,
    build,
    FARE,
    FX,
    subprocess,
    Path,
    sys,
    adapt,
    patch,
    final19,
)


def fixture(n):
    t = build("pure", 27100)
    t["id"] = f"invalidate-{n}"
    tool, loc = (FARE, 8 + n) if n <= 8 else (FX, 5 + n - 8)
    t["events"] = [
        dict(kind="expire_session", app="travel", after_call=dict(tool=tool, nth=loc))
    ]
    return t


def run(mode, out):
    label = None
    launch = subprocess.Popen

    def tasks(p):
        nonlocal label
        for label in range(1, 14):
            t = fixture(label)
            yield "revoke", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--serve",
                str(label),
                *cmd[3:],
            ]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", tasks),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-revoke.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    assert sys.argv[1] == "--serve"
    from exp_core.adapters import server

    t = fixture(int(sys.argv[2]))
    del sys.argv[1:3]
    with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
        server.main()
