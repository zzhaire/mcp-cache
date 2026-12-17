"""Positive and negative controls for a directory dependency, separate from the 90."""

from unittest.mock import patch
from pathlib import Path
import sys, subprocess
from stress17 import st, LIST
from runner22 import adapt, final19, check


def make(label):
    kind, after = label.split("-")
    t = st.fixture("quiet", 47100)
    t["id"] = "scope-" + label
    t["step_seconds"] = 10
    event = (
        {"kind": "catalog_update", "behavior": {"category_codes": True}}
        if kind == "code"
        else {"kind": "deposit", "account": "checking", "amount": 37}
    )
    if after == "time":
        event["at_time"] = 30
    else:
        event["after_call"] = dict(tool=LIST, nth=int(after))
    t["events"].append(event)
    for i, rule in enumerate(t["expected"]["answers"]):
        if after != "time" and i + 1 < int(after):
            continue

        def update(value):
            if kind == "code":
                return {"office": "O-07", "home": "H-12"}.get(value, value)
            return 537 if str(value) == "500" else value

        rule["contains"] = [update(x) for x in rule["contains"]]
        rule["labels"] = {str(update(k)): v for k, v in rule["labels"].items()}
    return t


def run(mode, out):
    out.mkdir(exist_ok=True, parents=True)
    launch = subprocess.Popen
    label = None

    def cases(part):
        nonlocal label
        for k in ["code", "bank"]:
            for trigger in ["time", "1", "2", "7", "12"]:
                label = k + "-" + trigger
                t = make(label)
                yield "spot", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", label, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-shock.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        run(sys.argv[1], Path(sys.argv[2]))
