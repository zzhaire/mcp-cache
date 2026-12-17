"""Independent development-only fixtures. Fixed membership, hidden per-account changes."""

from report import Trial, check, config, write, BAL, LIST, Access, patch, Path
from exp_core.lab.judge import score_row
import copy, random, sys

h = check.comp.harness
BASE = h.load_tasks()["lab-repeat-read"]
POLICY = check.comp.runner.resolve_policy("ours", config("receipts"))
KEYS = ("checking", "savings", "travel", "gifts", "bills")
SCENARIOS = (
    "quiet",
    "rare",
    "frequent",
    "between",
    "after_list",
    "last_revoke",
    "last_credit",
)
SEEDS = range(91000, 91100)
ROUNDS = 12


def make(mode, seed, parallel=False):
    t = copy.deepcopy(BASE)
    login = t["gold"][0]["steps"][0]
    rng = random.Random(seed)
    values = {k: (i + 1) * 10000 for i, k in enumerate(KEYS)}
    t.update(
        id=f"reports-{'par' if parallel else 'seq'}-{mode}-{seed}",
        turns=[],
        gold=[],
        events=[],
        agents=[],
        expected={"answers": [], "write_log": []},
    )
    t["initial"]["bank"]["accounts"] = {
        k: dict(owner="alice", balance=v) for k, v in values.items()
    }
    special = rng.randrange(1, ROUNDS)
    if parallel:
        # Independent, known keys. One decision per reader before dispatch.
        t["parallel"] = [[i, i + 1, i + 2] for i in range(1, ROUNDS + 1, 3)]
        t["turns"].append("Sign in to the bank using alice and pw-alice.")
        t["gold"].append({"steps": [login], "answer": "Signed in."})
        t["agents"].append("lead")
        special = 1
    for i in range(ROUNDS):
        order = list(KEYS)
        rng.shuffle(order)
        turn = len(t["turns"])
        event = None
        if (
            i
            and mode in ("rare", "frequent")
            and rng.random() < (0.05 if mode == "rare" else 0.30)
        ):
            event = dict(
                at_turn=turn,
                kind="deposit",
                account=rng.choice(KEYS),
                amount=rng.randint(1, 90),
            )
        if i == special and mode in (
            "between",
            "after_list",
            "last_revoke",
            "last_credit",
        ):
            when = (
                {"tool": LIST, "nth": i + 1}
                if mode == "after_list"
                else {"tool": BAL, "nth": 5 * i + (4 if mode.startswith("last") else 0)}
            )
            event = dict(after_call=when)
            if mode == "last_credit":
                event.update(kind="deposit", account=order[-1], amount=37)
            else:
                event.update(kind="expire_session", app="bank")
        if event:
            t["events"].append(event)
            if event["kind"] == "deposit":
                values[event["account"]] += event["amount"]
        t["agents"].append(("alpha", "beta", "gamma")[i % 3])
        q = "Tell me the current balance of every account I own."
        if parallel:
            q = "Tell me the current balances for " + ", ".join(order) + "."
        t["turns"].append(
            (
                "Sign in to the bank using alice and pw-alice. "
                if turn == 0
                else "Same user and host. "
            )
            + q
        )
        batch = [{"name": BAL, "arguments": {"account": k}, "as": k} for k in order]
        discover = [{"name": LIST, "arguments": {}, "as": "members"}]
        t["gold"].append(
            dict(
                steps=([login] if turn == 0 else [])
                + ([] if parallel else [discover])
                + [batch],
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
    trial = Trial(arm)
    with patch.object(Access, "call", trial.intercept(Access.call)):
        r = h.run_gold(task, POLICY)
    d = r["delivery"]
    assert not d["check_failed"] and d["delivered_reads"] >= ROUNDS * 6
    return dict(
        arm=arm,
        passed=score_row(r)["passed"],
        requests=r["requests"],
        balance_hits=trial.hits[BAL],
        directory_hits=trial.hits[LIST],
        stale_values=d.get("stale", 0),
        after_revocation=d.get("after_revocation", 0),
        deliveries=d["delivered_reads"],
        answer_ok=int(r["oracle"]["success"]),
    )


if __name__ == "__main__":
    mode = sys.argv[1]
    assert mode in SCENARIOS
    rows = []
    for seed in SEEDS:
        task = make(mode, seed)
        for arm in ("live", "full", "directory"):
            rows.append(
                dict(mode=mode, seed=seed, events=len(task["events"]), **run(task, arm))
            )
    write(Path(sys.argv[2]) / f"stress-{mode}.csv", rows)
