"""Paired, sequential five-account reports with hidden updates. No network/model."""

from pathlib import Path
from unittest.mock import patch
import copy
import csv
import random
import sys

from replay import Trial, config, check, Access, HERE
from policies import ARMS, BAL
from exp_core.lab.judge import score_row

h = check.comp.harness
BASE = h.load_tasks()["lab-repeat-read"]
POLICY = check.comp.runner.resolve_policy("ours", config("receipts"))
KEYS = ("checking", "savings", "travel", "gifts", "bills")
TEXT = "Give me a summary of the balances of all five accounts."
ROUNDS = 12
SCENARIOS = (
    "quiet",
    "rare",
    "frequent",
    "blind",
    "revoke",
    "burst",
    "last_credit",
    "last_revoke",
    "random_credit",
    "random_revoke",
)
SEEDS = range(61500, 61600)


def make(kind, seed):
    t = copy.deepcopy(BASE)
    login = t["gold"][0]["steps"][0]
    t.update(
        id=f"seq-{kind}-{seed}",
        turns=[],
        gold=[],
        events=[],
        expected={"answers": [], "write_log": []},
    )
    rng = random.Random(seed)
    start = {k: 10000 * (i + 1) for i, k in enumerate(KEYS)}
    t["initial"]["bank"]["accounts"] = {
        k: dict(owner="alice", balance=v) for k, v in start.items()
    }
    values = start.copy()
    special = rng.randrange(3, ROUNDS)
    for turn in range(ROUNDS):
        order = list(KEYS)
        rng.shuffle(order)
        event = None
        if (
            kind in ("rare", "frequent")
            and turn
            and rng.random() < (0.05 if kind == "rare" else 0.30)
        ):
            event = dict(
                at_turn=turn,
                kind="deposit",
                account=rng.choice(KEYS),
                amount=rng.randint(1, 90),
            )
        if kind == "blind" and turn == special:
            event = dict(
                after_call={"tool": BAL, "nth": 5 * turn + 2},
                kind="deposit",
                account=order[2],
                amount=77,
            )
        if kind == "revoke" and turn == special:
            event = dict(
                after_call={"tool": BAL, "nth": 5 * turn + 2},
                kind="expire_session",
                app="bank",
            )
        if kind == "burst" and special - 2 <= turn <= special:
            event = dict(
                at_turn=turn,
                kind="deposit",
                account=rng.choice(KEYS),
                amount=rng.randint(1, 90),
            )
        if (
            kind in ("last_credit", "last_revoke", "random_credit", "random_revoke")
            and turn == special
        ):
            offset = 4 if kind.startswith("last") else rng.randrange(1, 5)
            event = dict(after_call={"tool": BAL, "nth": 5 * turn + offset})
            if kind.endswith("credit"):
                event.update(kind="deposit", account=order[offset], amount=77)
            else:
                event.update(kind="expire_session", app="bank")
        if event:
            t["events"].append(event)
            if event["kind"] == "deposit":
                values[event["account"]] += event["amount"]
        t["turns"].append(TEXT)
        batch = [dict(name=BAL, arguments={"account": k}, **{"as": k}) for k in order]
        t["gold"].append(
            dict(
                steps=([login] if not turn else []) + [batch],
                answer=", ".join(k + " {" + k + "[balance]}" for k in KEYS),
            )
        )
        t["expected"]["answers"].append(
            dict(
                turn=turn,
                contains=list(values.values()),
                labels={str(v): k for k, v in values.items()},
            )
        )
    return t


def run(task, arm):
    test = Trial(arm)
    dispatch = test.intercept(Access.call)
    nxt = h.TurnScript.next_calls

    def step(script):
        calls = nxt(script)
        test.allow = test.cache.eligible_batch(TEXT, calls or [])
        return calls

    def call(host, name, args, op):
        if name == BAL:
            test.pending[id(args)] = test.allow
        return dispatch(host, name, args, op)

    with (
        patch.object(h.TurnScript, "next_calls", step),
        patch.object(Access, "call", call),
    ):
        r = h.run_gold(task, POLICY)
    assert not r["delivery"].get("check_failed")
    assert r["delivery"]["delivered_reads"] == len(KEYS) * ROUNDS
    answers = r["answers"]
    turns_ok = sum(
        all(str(v) in ans for v in want["contains"])
        for ans, want in zip(answers, task["expected"]["answers"], strict=True)
    )
    return dict(
        arm=arm,
        passed=score_row(r)["passed"],
        answer_passed=int(r["oracle"]["success"]),
        correct_turns=turns_ok,
        requests=r["requests"],
        hits=test.cache.hits,
        detected=test.cache.changes,
        stale=r["delivery"].get("stale", 0),
        revoked=r["delivery"].get("after_revocation", 0),
    )


if __name__ == "__main__":
    mode = sys.argv[1]
    assert mode in SCENARIOS
    with (Path(sys.argv[2]) / f"risk-{mode}.csv").open("w") as f:
        for seed in (SEEDS if mode in SCENARIOS[:6] else range(78100, 78200)):
            t = make(mode, seed)
            for arm in ARMS:
                row = dict(
                    scenario=mode, seed=seed, events=len(t["events"]), **run(t, arm)
                )
                if seed in (61500, 78100) and arm == ARMS[0]:
                    writer = csv.DictWriter(
                        f, fieldnames=list(row), lineterminator="\n"
                    )
                    writer.writeheader()
                writer.writerow(row)
            f.flush()
