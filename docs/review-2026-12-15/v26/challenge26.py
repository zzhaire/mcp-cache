"""Independent fixed and changing workloads. Reference execution is outside the planner."""

from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
import random, sys, subprocess
from runner22 import adapt, check, final19
from plan26 import FARE, FX, Work, Model

from trial16 import write
from pressure24 import score_row
import pressure24
from functools import lru_cache

original = check.cases


@lru_cache(None)
def source():
    return next(t for s, k, t in original("transfer") if k.endswith("gain_sessions"))


CARD = "get_credit_card_balance"
KINDS = "quiet entry expiry source midfx midprice fxgate faregate reordered future futurefx pure delayedrevoke".split()


def build(kind, seed):
    t = deepcopy(source())
    for k in ("team", "agents", "seed", "overlay", "parallel"):
        t.pop(k, None)
    t["id"] = f"quote-{kind}-{seed}"
    t["family"] = "diagnostic"
    t["events"] = []
    t["faults"] = []
    snapshot = t["initial"]["TravelAPI"]
    card = next(iter(snapshot["credit_card_list"]))
    balance = snapshot["credit_card_list"][card]["balance"]
    login = [c for c in t["gold"][0]["steps"][0] if c["arguments"]["app"] == "travel"]
    row = deepcopy(t["gold"][2])
    rng = random.Random(seed)
    n = 4
    date = f"2026-12-{rng.randint(1,28):02d}"
    amount = rng.choice([50, 100, 200, 300])
    for c in row["steps"][0]:
        if c["name"] == FARE:
            c["arguments"]["travel_date"] = date
        elif c["name"] == FX:
            c["arguments"]["value"] = amount
    query = (
        t["turns"][2].replace("2026-12-15", date).replace("100 USD", f"{amount} USD")
    )
    row["answer"] = row["answer"].replace("100 USD", f"{amount} USD")
    t["turns"] = [query] * n
    t["turns"][0] = (
        source()["turns"][0].split("Sign in to an app before using it.")[0]
        + "Sign in to travel. "
        + query
    )
    t["gold"] = [deepcopy(row) for _ in range(n)]
    if kind == "reordered":
        for g in t["gold"]:
            rng.shuffle(g["steps"][0])
    t["gold"][0]["steps"].insert(0, login)
    pos = rng.randrange(1, n)
    later = kind in ("future", "futurefx", "delayedrevoke")
    if later:
        pos = n - 2
    checks = []
    for j, g in enumerate(t["gold"]):
        if kind == "pure" or later and j != n - 1:
            continue
        checks.append(j)
        if later:
            t["turns"][j] = "Please help."
            g["steps"] = []
            g["answer"] = "Card"
        t["turns"][j] += f" Also give me the balance of card {card}."
        g["steps"].append(
            [
                dict(
                    name=CARD,
                    arguments=dict(card_id=card, access_token=snapshot["access_token"]),
                    **{"as": "balance"},
                )
            ]
        )
        g["answer"] += "; balance {balance[card_balance]}"
    when = None
    if kind == "delayedrevoke":
        t["events"].append(dict(kind="expire_session", app="travel", at_turn=n - 1))
    elif kind == "expiry":
        t["events"].append(dict(kind="expire_session", app="travel", at_turn=pos))
    elif kind == "source":
        t["events"].append(
            dict(
                kind="expire_session",
                app="travel",
                after_call=dict(tool=FARE, nth=8 * pos + 1),
            )
        )
    elif kind in (
        "midfx",
        "midprice",
        "fxgate",
        "faregate",
        "entry",
        "future",
        "futurefx",
    ):
        e = dict(
            kind="add",
            target="TravelAPI",
            path=["credit_card_list", card, "balance"],
            value=17,
        )
        if kind == "entry":
            e["at_turn"] = pos
        else:
            tool = FX if kind in ("midfx", "fxgate", "futurefx") else FARE
            size = 5 if tool == FX else 8
            e["after_call"] = dict(
                tool=tool,
                nth=pos * size
                + (size if kind.endswith("gate") or later else rng.randrange(1, size)),
            )
        t["events"].append(e)
        when = pos
    t["expected"] = dict(
        answers=[
            dict(turn=i, contains=[balance + (17 if when != None and i >= when else 0)])
            for i in checks
        ],
        write_log=[],
    )
    return t


def local(out, n, modes):
    rows = []
    with (
        patch.object(pressure24, "Stage", Work),
        patch.object(pressure24, "Roster", Model),
    ):
        for seed in range(26000, 26000 + n):
            for kind in KINDS:
                t = build(kind, seed)
                ref, _ = pressure24.attempt(t, "base")
                assert score_row(ref)["passed"] and not any(
                    "<none>" in a for a in ref["answers"]
                ), (seed, kind)
                for mode in modes:
                    r, stats = pressure24.attempt(t, mode)
                    rows.append(
                        dict(
                            seed=seed,
                            kind=kind,
                            mode=mode,
                            pass_card=int(score_row(r)["passed"]),
                            exact=int(r["answers"] == ref["answers"]),
                            state=int(r["final_state"] == ref["final_state"]),
                            effects=int(
                                r["writes"] == ref["writes"]
                                and r["fault_hits"] == ref["fault_hits"]
                            ),
                            before=ref["requests"],
                            after=r["requests"],
                            fallback=stats["fallback"],
                            computed=stats["cover"],
                        )
                    )
    write(out / "pressure.csv", rows)


def run(mode, out):
    label = None
    launch = subprocess.Popen

    def tasks(p):
        nonlocal label
        for label in KINDS:
            t = build(label, 26000)
            yield "quote", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", label, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", tasks),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-quote.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = build(sys.argv[2], 26000)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        local(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])
