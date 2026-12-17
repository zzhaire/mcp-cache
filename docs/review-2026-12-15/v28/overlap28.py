"""Independent stress copies targeting the two observed multi-agent fan-out windows."""

from copy import deepcopy
from runner22 import check
from pathlib import Path
from unittest.mock import patch
import subprocess, sys
from functools import lru_cache

original = check.cases


@lru_cache(None)
def template():
    return next(t for s, k, t in original("extra") if k == "lab-par-overlap")


def fixture(kind, n):
    t = deepcopy(template())
    t["id"] = f"shared-{kind}-{n}"
    marker = dict(tool="shop_get_item", nth=n)
    t["events"] = [dict(kind="expire_session", app="shop", after_call=marker)]
    if kind == "format":
        # A temporary change only at the second delivery. The overlay checks final values,
        # so compare against the actual baseline trace as well as the built-in grade.
        t["events"] = [
            dict(
                kind="catalog_update",
                behavior=dict(category_codes=code),
                after_call=dict(tool="shop_get_item", nth=n + i),
            )
            for i, code in enumerate((True, False))
        ]
    return t


def run(out):
    import run27

    launch = subprocess.Popen
    params = None

    def cases(p):
        nonlocal params
        for kind in ("expire", "format"):
            for n in (3, 7):
                params = [kind, str(n)]
                t = fixture(kind, n)
                yield "overlap", t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", *params, *cmd[3:]]
        return launch(cmd, *a, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        run27.run("verified", "checks", out)
    (out / "verified-checks.csv").rename(out / "verified-overlap.csv")


if __name__ == "__main__":
    from exp_core.adapters import server

    assert sys.argv[1] == "--serve"
    t = fixture(sys.argv[2], int(sys.argv[3]))
    del sys.argv[1:4]
    with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
        server.main()
