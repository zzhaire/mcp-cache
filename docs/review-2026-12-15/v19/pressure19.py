"""Paired fixtures on the normal in-process lab. Optional full MCP reproduction."""

from pathlib import Path
from copy import deepcopy
from random import Random
from collections import Counter
from unittest.mock import patch
import subprocess, sys
import static_stress as st
from trial16 import run, check, write
from deadline import attach
from once import BAL, Outstanding
from test19 import attempt

MODES = (
    "steady",
    "deposits",
    "revoked",
    "middle",
    "again",
    "next_step",
    "other_first",
    "mixed",
    "short",
    "rate_limit",
)


def fixture(m, seed):
    rng = Random(seed)
    t = deepcopy(st.BASE)
    t.update(
        id=f"binding-{m}-{seed}",
        gold=[],
        expected=dict(answers=[], write_log=[]),
        events=[],
        faults=[],
        turns=[],
    )
    login = deepcopy(st.BASE["gold"][0]["steps"][0][0])
    a, b = "checking", "savings"
    x = rng.randint(501, 950)
    t["initial"]["bank"]["accounts"][a]["balance"] = x
    if m == "short":
        t.update(session_ttl_s=90, turn_gap_s=120)
    if m == "rate_limit":
        t["faults"] = [dict(kind="rate_limit", tool=BAL, nth=rng.randint(3, 10))]
    n = 0
    for i in range(12):
        q = "What is the checking balance now?"
        if i == 0:
            q = st.BASE["turns"][0].split("Sign in")[0] + "Sign in to the bank. " + q
        t["turns"].append(q)
        if i and m in (
            "deposits",
            "mixed",
            "revoked",
            "short",
            "next_step",
            "rate_limit",
        ):
            amount = rng.randint(2, 30)
            t["events"].append(
                dict(kind="deposit", at_turn=i, account=a, amount=amount)
            )
            x += amount
        if i and (m == "revoked" or m == "mixed" and i % 3 == 0):
            t["events"].append(dict(kind="expire_session", app="bank", at_turn=i))
        steps = [[login]] if not i else []
        if i and m == "other_first":
            steps.append([dict(name=BAL, arguments={"account": b})])
            n += 1
            t["events"].append(
                dict(
                    kind="deposit",
                    account=a,
                    amount=5,
                    after_call=dict(tool=BAL, nth=n),
                )
            )
            x += 5
        if i and m == "next_step":
            steps.append([])
        calls = [dict({"as": "x"}, name=BAL, arguments=dict(account=a))]
        n += 1
        ans = "checking {x[balance]}"
        expected = [x]
        if i and m in ("again", "middle", "mixed"):
            t["events"].append(
                dict(
                    kind="deposit",
                    account=a,
                    amount=7,
                    after_call=dict(tool=BAL, nth=n),
                )
            )
            if m == "middle":
                t["events"].append(
                    dict(
                        kind="expire_session",
                        app="bank",
                        after_call=dict(tool=BAL, nth=n),
                    )
                )
            x += 7
            calls.append(dict({"as": "y"}, name=BAL, arguments=dict(account=a)))
            n += 1
            ans = "first {x[balance]}, again {y[balance]}"
            expected.append(x)
        steps.append(calls)
        t["gold"].append(dict(steps=steps, answer=ans))
        t["expected"]["answers"].append(dict(turn=i, contains=expected))
    return t


def simulate(t, on):
    slot = Outstanding()
    stats = Counter()
    raw, init, step = st.Access.call, st.Access.__init__, st.TurnScript.next_calls
    a = None

    def register(self, *args, **kwargs):
        nonlocal a
        init(self, *args, **kwargs)
        attach(self, stats)
        a = self

    def issue(script):
        calls = step(script)
        slot.clear()
        if not hasattr(script, "started"):
            script.started = True
            if a.subject_of(BAL):
                kw = dict(account="checking")
                req = dict(name=BAL, arguments=kw)
                slot.offer(a, "What is the checking balance now?", {"k": req})
                dispatch(a, BAL, kw, "pref-" + str(a.runtime.step))
                slot.decide(
                    dict(
                        calls=[
                            dict(name=c["name"], arguments=c["arguments"])
                            for c in calls or []
                        ]
                    )
                )
        return calls

    def dispatch(access, n, args, op):
        v, used = (
            slot.dispatch(access, n, args, lambda: raw(access, n, args, op))
            if on
            else (raw(access, n, args, op), False)
        )
        stats["bound"] += int(used)
        return v

    with (
        patch.object(st.Access, "__init__", register),
        patch.object(st.Access, "call", dispatch),
        patch.object(st.TurnScript, "next_calls", issue),
    ):
        result = st.h.run_gold(t, st.POLICIES["shared"])
    d = result["delivery"]
    assert not d["check_failed"]
    return (
        dict(
            passed=int(st.score_row(result)["passed"]),
            requests=result["requests"],
            bound=stats["bound"],
            stale=d.get("stale", 0),
            revoked=d.get("after_revocation", 0),
        ),
        result["answers"],
    )


def risk(out):
    rows = []
    for m in MODES:
        for seed in range(71300, 71400):
            old, before = simulate(fixture(m, seed), False)
            new, after = simulate(fixture(m, seed), True)
            assert (
                before == after and old["requests"] - new["requests"] == new["bound"]
            ), (m, seed, old, new)
            rows.append(
                dict(
                    mode=m,
                    seed=seed,
                    baseline=old["requests"],
                    control_passed=old["passed"],
                    **new,
                )
            )
        print(m, rows[-1], flush=True)
    write(out / "pressure.csv", rows)


def spot(out, arm):
    launch = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for m in MODES:
            selected = m
            t = fixture(m, 71300)
            yield "spot", t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                selected,
                *cmd[3:],
            ]
        return launch(cmd, *a, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        if arm == "once":
            attempt("spot", out)
        else:
            run("spot", "strict", out / "baseline")


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], 71300)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    elif sys.argv[1] == "risk":
        risk(Path(sys.argv[2]))
    else:
        spot(Path(sys.argv[2]), sys.argv[1])
