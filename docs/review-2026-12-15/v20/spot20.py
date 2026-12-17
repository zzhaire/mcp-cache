"""Full MCP twins. Independently vary an unannounced revocation at a read boundary."""

from pathlib import Path
import subprocess, sys
from unittest.mock import patch
from policy import experiment
from stress14 import bank
from stress17 import sample
from preserve import make
from trial16 import check
import final19

SCENARIOS = (
    "bank",
    "shop",
    "bank-expire",
    "shop-expire",
    "bank-after",
    "shop-after",
    "bank-trigger",
    "shop-second",
    "between",
    "mid_revoke",
    "price",
    "stock",
)


def scenario(m, seed):
    if m in SCENARIOS[6:]:
        return make(m)
    b = m.startswith("bank")
    t = bank("bank_deposit", seed) if b else sample("quiet", seed)
    t["id"] = f"probe-{m}-{seed}"
    if m.endswith(("expire", "after")):
        trigger = (
            dict(at_turn=1)
            if m.endswith("expire")
            else dict(
                after_call=dict(
                    tool=(
                        "bank_get_balance"
                        if b
                        else t["gold"][0]["steps"][-1][-1]["name"]
                    ),
                    nth=5 if b else 1,
                )
            )
        )
        t["events"].append(
            dict(kind="expire_session", app="bank" if b else "shop", **trigger)
        )
    return t


def run(mode, out):
    launch = subprocess.Popen

    def cases(part):
        nonlocal selected
        for selected in SCENARIOS:
            t = scenario(selected, 46210)
            yield "spot", selected, t

    selected = None

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", selected, *cmd[3:]]
        return launch(cmd, *a, **kw)

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        experiment(mode),
    ):
        final19.main("spot", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = scenario(sys.argv[2], 46210)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        run(sys.argv[1], Path(sys.argv[2]))
