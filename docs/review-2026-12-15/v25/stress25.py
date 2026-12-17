"""Independent randomized business reports. Pair quiet and disturbed versions at the same seed."""

from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import random, sys, subprocess
from stress17 import st
from trial16 import write, check
from runner22 import adapt, final19
from pressure24 import score_row
from adaptive25 import Router, Session, ITEM, LIST, BAL, ACCOUNTS
import pressure24

KINDS = "quiet bank shop detail between revoke deposit encoding".split()


def read(n, args=None, alias=None):
    c = dict(name=n, arguments=args or {})
    if alias:
        c["as"] = alias
    return c


def fixture(kind, seed):
    rng = random.Random(seed)
    t = st.fixture("quiet", seed)
    t["id"] = f"report-{kind}-{seed}"
    count = 8
    t["agents"] = t["agents"][:count]
    spec = t["initial"]
    acct = spec["bank"]["accounts"]
    for i in range(rng.randrange(2, 6)):
        acct["fund" + chr(i + 97)] = {
            "owner": "alice",
            "balance": rng.randrange(2200, 8800),
        }
    ids = sorted(k for k, v in acct.items() if v["owner"] == "alice")
    skus = list(spec["shop"]["items"])
    rng.shuffle(skus)
    names = [spec["shop"]["items"][k]["name"] for k in skus]
    start = rng.randrange(2, 6)
    delay = rng.randrange(21, 110)
    login = t["gold"][0]["steps"][0]
    roles = ["For the analysis: ", "For the report: ", "For the audit: "]
    t["turns"] = []
    t["gold"] = []
    t["expected"]["answers"] = []
    s = spec["shop"]["items"]
    q = (
        "Tell me: the balance of every bank account that belongs to me; the category of the shop items named "
        + " and ".join(names)
        + "; the exchange rate of every currency the reference app lists."
    )
    if kind in ("bank", "shop", "detail", "deposit"):
        e = dict(kind="deposit", account="checking", amount=delay)
        if kind == "deposit":
            e.update(at_turn=start)
        elif kind == "detail":
            e.update(after_call=dict(tool=ITEM, nth=start * len(skus)))
        else:
            e.update(
                after_call=dict(
                    tool=ACCOUNTS if kind == "bank" else LIST, nth=start + 1
                )
            )
        t["events"].append(e)
    if kind == "revoke":
        t["events"].append(dict(kind="expire_session", app="shop", at_turn=start))
    if kind in ("between", "encoding"):
        e = dict(kind="catalog_update", behavior={"category_codes": True})
        if kind == "between":
            e.update(after_call=dict(tool=ITEM, nth=start * len(skus) + 1))
        else:
            e.update(at_turn=start)
        t["events"].append(e)
    for j in range(count):
        prefix = (
            "Sign in to the bank and shop as alice, password pw-alice. "
            if j == 0
            else roles[j % 3]
        )
        t["turns"].append(prefix + q)
        steps = [login] if not j else []
        steps.append([read(ACCOUNTS), read(LIST), read("ref_list_currencies")])
        last = []
        text = []

        def add(tool, args, key, field, name, val):
            last.append(read(tool, args, key))
            text.append(name + " {" + key + "[" + field + "]}")
            t["expected"]["answers"].append(
                dict(turn=j, contains=[val], labels={str(val): name})
            )

        for k in ids:
            val = acct[k]["balance"] + (
                delay
                if k == "checking"
                and j >= start
                and kind in ("bank", "shop", "detail", "deposit")
                else 0
            )
            add(BAL, {"account": k}, k, "balance", k, val)
        for i, k in enumerate(skus):
            val = s[k]["category"]
            if (kind == "between" and (j > start or j == start and i > 0)) or (
                kind == "encoding" and j >= start
            ):
                val = {"office": "O-07", "home": "H-12"}[val]
            add(ITEM, {"sku": k}, names[i], "category", names[i], val)
        for k, val in spec["ref"]["rates"].items():
            add("ref_get_rate", {"currency": k}, k, "rate", k, val)
        steps.append(last)
        t["gold"].append(dict(steps=steps, answer="; ".join(text)))
    return t


def small(out, n, modes):
    rows = []
    with (
        patch.object(pressure24, "Stage", Router),
        patch.object(pressure24, "Roster", Session),
    ):
        for seed in range(25100, 25100 + n):
            for kind in KINDS:
                t = fixture(kind, seed)
                ref, _ = pressure24.attempt(t, "strict")
                assert score_row(ref)["passed"], (
                    seed,
                    kind,
                    ref["oracle"]["checks"][:1],
                )
                for mode in modes:
                    run, stats = pressure24.attempt(t, mode)
                    rows.append(
                        dict(
                            mode=mode,
                            seed=seed,
                            kind=kind,
                            passed=int(score_row(run)["passed"]),
                            exact=int(ref["answers"] == run["answers"]),
                            same_state=int(ref["final_state"] == run["final_state"]),
                            same_errors=int(ref["errors"] == run["errors"]),
                            before=ref["requests"],
                            after=run["requests"],
                            cover=stats["cover"],
                            directory=stats["direct"] + stats["bound_rosters"],
                        )
                    )
    write(out / "pressure25.csv", rows)


def run(mode, out):
    launch = subprocess.Popen
    key = None

    def cases(part):
        nonlocal key
        for key in KINDS:
            t = fixture(key, 25100)
            yield "report", t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", key, *cmd[3:]]
        return launch(cmd, *a, **kw)

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-reports.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], 25100)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        small(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])
