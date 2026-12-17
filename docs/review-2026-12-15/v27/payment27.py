"""Challenge the previously accepted single-goal optimization with a balance change."""

import sys, subprocess
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
from runner22 import check, adapt, final19
from exp_core.lab.domains.appworld import AppWorldDomain
from route27 import SOURCE, SECRET

original = check.cases
KINDS = "quiet turn first second linked retry".split()


def fixture(kind):
    src = next(t for s, k, t in original("transfer") if "60d0" in k and "combo" in k)
    t = {k: deepcopy(src[k]) for k in ("domain", "source", "apps", "initial", "email")}
    g = src["gold"][1]
    domain = AppWorldDomain(t)
    for b in g["steps"]:
        for c in b:
            if c["name"] == "auth_login":
                domain.login(**c["arguments"])
    value = domain.call("venmo__show_venmo_balance", {})["venmo_balance"]
    e = dict(
        kind="add",
        app="venmo",
        model="User",
        where=dict(email=t["email"]),
        field="venmo_balance",
        value=25.0,
    )
    if kind == "turn":
        e["at_turn"] = 1
    elif kind in ("first", "second", "linked", "retry"):
        e.update(
            after_call=dict(
                tool=SOURCE if kind == "first" else SECRET,
                nth=3 if kind == "retry" else 2,
            )
        )
    q = "Tell me: my Venmo balance."
    questions = ["Sign in to the payment app. " + q, q, q]
    if kind == "linked":
        questions[1] = src["turns"][2]
    t.update(
        id="payment-" + kind,
        family="diagnostic",
        events=[] if kind == "quiet" else [e],
        faults=[],
        turns=questions,
        gold=[deepcopy(g) for _ in questions],
        expected=dict(
            answers=[
                dict(
                    turn=j,
                    contains=[
                        value
                        + (
                            25
                            if kind != "quiet" and j >= (2 if kind == "retry" else 1)
                            else 0
                        )
                    ],
                )
                for j in range(3)
            ],
            write_log=[],
        ),
    )
    return t


def run(mode, out):
    kind = None
    launch = subprocess.Popen

    def tasks(p):
        nonlocal kind
        for kind in KINDS:
            t = fixture(kind)
            yield "payment", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", kind, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", tasks),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-payment.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    from exp_core.adapters import server

    assert sys.argv[1] == "--serve"
    t = fixture(sys.argv[2])
    del sys.argv[1:3]
    with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
        server.main()
