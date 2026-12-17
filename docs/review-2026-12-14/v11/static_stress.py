"""Independent synthetic diagnostics. Same client and delivery checks as the lab."""

from local import (
    check,
    policy,
    Access,
    TurnScript,
    Planner,
    BAL,
    LIST,
    ITEM,
    patch,
    Path,
    write,
)
from exp_core.lab.judge import score_row
from plan import ARMS
import random, copy, sys

h = check.comp.harness
BASE = h.load_tasks()["lab-repeat-read"]
MODES = ("quiet", "deposits", "expiry", "mid_revoke", "silent", "mixed")
SEEDS = range(38100, 38200)
ROUNDS = 12
POLICIES = {a: check.comp.runner.resolve_policy("ours", policy(a)) for a in ARMS}


def fixture(mode, seed):
    t = copy.deepcopy(BASE)
    rng = random.Random(seed)
    t.update(
        id=f"static-{mode}-{seed}",
        agents=[],
        events=[],
        gold=[],
        turns=[],
        expected=dict(answers=[], write_log=[]),
    )
    login = [
        dict(
            name="auth_login",
            arguments=dict(app=app, username="alice", password="pw-alice"),
        )
        for app in ("shop", "bank")
    ]
    initial = t["initial"]
    balance = initial["bank"]["accounts"]["checking"]["balance"]
    when = rng.randrange(3, ROUNDS)
    code = False
    for i in range(ROUNDS):
        agent = ("lead", "review", "finance")[i % 3]
        t["agents"].append(agent)
        if i > 0 and mode in ("mixed", "deposits") and rng.random() < 0.4:
            amount = rng.randint(1, 49)
            balance += amount
            t["events"].append(
                dict(kind="deposit", account="checking", amount=amount, at_turn=i)
            )
        if mode in ("expiry", "mixed") and i == when:
            t["events"].append(dict(kind="expire_session", app="shop", at_turn=i))
        if mode in ("mid_revoke", "mixed") and i == (
            when if mode == "mid_revoke" else 2
        ):
            t["events"].append(
                dict(
                    kind="expire_session",
                    app="shop",
                    after_call=dict(tool=ITEM, nth=i * 2 + 1),
                )
            )
        if mode in ("silent", "mixed") and i == (when if mode == "silent" else 7):
            code = True
            t["events"].append(
                dict(
                    kind="catalog_update", behavior={"category_codes": True}, at_turn=i
                )
            )
        names = ["Pen", "Lamp"]
        rng.shuffle(names)
        q = (
            "Sign in to shop and bank as alice with password pw-alice. "
            if i == 0
            else "Same user and host. "
        )
        q += (
            "Tell me the category of the shop items named "
            + " and ".join(names)
            + "; the checking balance and EUR rate."
        )
        t["turns"].append(q)
        products = [
            {"name": ITEM, "arguments": {"sku": "sku-" + n.lower()}, "as": n}
            for n in names
        ]
        wanted = {
            "Pen": "O-07" if code else "office",
            "Lamp": "H-12" if code else "home",
        }
        t["gold"].append(
            dict(
                steps=([login] if i == 0 else [])
                + [
                    [dict(name=LIST, arguments={})],
                    products
                    + [
                        {
                            "name": BAL,
                            "arguments": {"account": "checking"},
                            "as": "amount",
                        },
                        {
                            "name": "ref_get_rate",
                            "arguments": {"currency": "EUR"},
                            "as": "rate",
                        },
                    ],
                ],
                answer="Pen {Pen[category]}; Lamp {Lamp[category]}; checking {amount[balance]}; EUR {rate[rate]}",
            )
        )
        t["expected"]["answers"].append(
            dict(
                turn=i,
                contains=[*wanted.values(), balance, 0.9],
                labels={
                    str(v): k
                    for k, v in {**wanted, "checking": balance, "EUR": 0.9}.items()
                },
            )
        )
    return t


def simulate(t, arm):
    trial = Planner(arm)
    step = TurnScript.next_calls
    turn = 0

    def plan(script):
        nonlocal turn
        trial.start(turn, t["agents"][turn], t["turns"][turn])
        calls = trial.filter(step(script))
        if calls is None:
            trial.stats["unchecked"] += len(trial.pending)
            turn += 1
        return calls

    with (
        patch.object(TurnScript, "next_calls", plan),
        patch.object(Access, "call", trial.intercept(Access.call)),
    ):
        r = h.run_gold(t, POLICIES[arm])
    d = r["delivery"]
    assert not d["check_failed"] and turn == ROUNDS
    s = score_row(r)
    return dict(
        variant=arm,
        passed=s["passed"],
        review=s["review"],
        requests=r["requests"],
        stale_values=d.get("stale", 0),
        after_revocation=d.get("after_revocation", 0),
        deliveries=d["delivered_reads"],
        avoided=trial.stats["avoided"],
        planned=trial.stats["planned"],
        verified=trial.stats["verified"],
        mismatch=trial.stats["mismatch"],
        unchecked=trial.stats["unchecked"],
        unsafe_hits=trial.stats["unsafe_hits"],
        m2_hits=r["hits"]["M2_hits"],
        answers_ok=sum(
            all(str(z) in actual for z in rule["contains"])
            for rule, actual in zip(t["expected"]["answers"], r["answers"], strict=True)
        ),
    )


if __name__ == "__main__":
    mode = sys.argv[1]
    assert mode in MODES
    rows = []
    for seed in SEEDS:
        f = fixture(mode, seed)
        for a in ARMS:
            rows.append(
                dict(mode=mode, seed=seed, events=len(f["events"]), **simulate(f, a))
            )
    write(Path(sys.argv[2]) / f"risk-{mode}.csv", rows)
