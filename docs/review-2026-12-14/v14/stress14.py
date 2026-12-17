"""Adversarial bank fixtures and in-process paired runs through the lab executor."""

from pathlib import Path
import sys, random
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v11"))
from static_stress import (
    fixture,
    MODES,
    SEEDS,
    h,
    score_row,
    POLICIES,
    Access,
    Planner,
    TurnScript,
    write,
)
from hostplan import HostPlan, call, ACCOUNTS, BAL, APP

BANK = ("bank_deposit", "bank_revoke", "bank_mixed")


def bank(mode, seed):
    rng = random.Random(seed)
    t = fixture("quiet", seed)
    t.update(id=f"{mode}-{seed}", strict_ownership=True)
    accounts = ["checking", "savings", "bills", "travel", "cash"]
    rng.shuffle(accounts)
    values = {n: 1000 * (i + 1) for i, n in enumerate(accounts)}
    t["initial"]["bank"]["accounts"] = {
        n: dict(owner="alice", balance=v) for n, v in values.items()
    }
    t["initial"]["bank"]["accounts"]["other"] = dict(owner="bob", balance=13)
    for i in range(12):
        if i and mode != "bank_revoke":
            offset = rng.randrange(1, 5)
            change = accounts[rng.randrange(offset, 5)]
            amount = rng.randint(1, 29)
            t["events"].append(
                dict(
                    kind="deposit",
                    account=change,
                    amount=amount,
                    after_call=dict(tool=BAL, nth=5 * i + offset),
                )
            )
            values[change] += amount
        if i in (3, 8) and mode != "bank_deposit":
            t["events"].append(
                dict(
                    kind="expire_session",
                    app="bank",
                    after_call=dict(tool=BAL, nth=5 * i + 2),
                )
            )
        t["turns"][i] = (
            "Sign in to the bank as alice with password pw-alice. " if i == 0 else ""
        ) + "Tell me: the balance of every bank account that belongs to me."
        login = (
            [[call("auth_login", app="bank", username="alice", password="pw-alice")]]
            if i == 0
            else []
        )
        calls = [dict(call(BAL, account=n), **{"as": n}) for n in accounts]
        t["gold"][i] = dict(
            steps=login + [[call(ACCOUNTS)], calls],
            answer="; ".join(n + ": {" + n + "[balance]}" for n in accounts),
        )
        t["expected"]["answers"][i] = dict(
            turn=i,
            contains=list(values.values()),
            labels={str(v): n for n, v in values.items()},
        )
    return t


def test(t, mode):
    planner = Planner("shared")
    host = HostPlan(mode)

    def register(*args, **kw):
        planner.host = Access(*args, **kw)
        return planner.host

    orig = TurnScript.next_calls
    record = TurnScript.record
    turn = frames = auto = delegated = 0
    first = True

    def step(script):
        nonlocal first, turn, frames, auto, delegated
        frames += 1
        q = t["turns"][turn]
        speaker = t["agents"][turn]
        planner.start(turn, speaker, q)
        if first and planner.host:
            host.begin(
                q,
                planner.host,
                speaker,
                t["id"],
                [{"name": n} for n in planner.host.lab_contract],
                False,
            )
        first = False
        routes = (
            planner.routes.get(None, {})
            if planner.host and planner.bind(planner.host)
            else {}
        )
        candidate = host.decide(routes)
        expected = planner.filter(orig(script))
        if candidate:
            _, calls = candidate
            assert calls == [call(c["name"], **c["arguments"]) for c in expected], (
                t["id"],
                turn,
            )
            delegated += len(calls)
            auto += 1
            # Keep only test-local output labels from the reference for the fixed answer renderer.
            return [
                dict(c, **({"as": e["as"]} if "as" in e else {}))
                for c, e in zip(calls, expected, strict=True)
            ]
        if expected is None:
            assert not planner.pending
            turn += 1
            first = True
            host.finish()
        return expected

    def observe(script, calls, results):
        batch = [
            (call(c["name"], **c["arguments"]), r)
            for c, r in zip(calls, results, strict=True)
            if c["name"] in APP
        ]
        host.observe(batch)
        record(script, calls, results)

    with (
        patch.object(h, "Access", register),
        patch.object(TurnScript, "record", observe),
        patch.object(TurnScript, "next_calls", step),
        patch.object(Access, "call", planner.intercept(Access.call)),
    ):
        r = h.run_gold(t, POLICIES["shared"])
    d = r["delivery"]
    assert not d["check_failed"] and turn == len(t["turns"])
    return (
        dict(
            host_plan=mode,
            passed=score_row(r)["passed"],
            requests=r["requests"],
            logical=r["logical_calls"],
            auto=auto,
            frames=frames,
            reads=delegated,
            m2_hits=r["hits"]["M2_hits"],
            stale_values=d["stale"] + d["stale_references"],
            after_revocation=d["after_revocation"],
        ),
        r["answers"],
    )


def main(m, out):
    rows = []
    for seed in SEEDS:
        t = (bank if m in BANK else fixture)(m, seed)
        baseline = None
        for variant in ("base", "single", "batch"):
            r, answers = test(t, variant)
            if baseline is None:
                baseline = answers
            assert answers == baseline
            rows.append(dict(scenario=m, seed=seed, **r))
    write(out / f"risk-{m}.csv", rows)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
