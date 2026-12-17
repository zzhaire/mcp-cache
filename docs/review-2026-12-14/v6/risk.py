"""Unmodified LabWorld. Events are inputs to the test environment only."""

import csv
from collections import Counter
from random import Random

from parallel import BAL, HERE, check
from exp_core.lab.world import LabWorld
from ours.balance_wave import Binding, Demand, read_round

TASK = check.comp.harness.load_tasks()["lab-repeat-read"]
LOGIN = TASK["gold"][0]["steps"][0][0]["arguments"]
TRANSFER = dict(source="checking", target="savings", amount=50)


def write(name, rows):
    with (HERE / name).open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def world(events):
    w = LabWorld({**TASK, "events": events})
    assert w.invoke("auth_login", LOGIN)["ok"]
    return w


def twins():
    rows = []
    traces = []
    for case, changes in [
        ("quiet", []),
        ("external_credit", [dict(kind="deposit", account="savings", amount=70)]),
        ("revoked", [dict(kind="expire_session", app="bank")]),
    ]:
        # Even after the same transfer, a fresh verification of the source,
        # its transfer list, and the account directory, a target can change.
        w = world(
            [
                {**e, "after_call": {"tool": "bank_list_accounts", "nth": 1}}
                for e in changes
            ]
        )
        history = []

        def call(name, **args):
            reply = w.invoke(name, args)
            w.note(name)
            return reply

        for name, args in [
            (BAL, {"account": "checking"}),
            (BAL, {"account": "savings"}),
            ("bank_transfer", TRANSFER),
            (BAL, {"account": "checking"}),
            ("bank_list_transfers", {"account": "checking"}),
            ("bank_list_accounts", {}),
        ]:
            history.append(call(name, **args)["value"])
        traces.append(history)
        target = call(BAL, account="savings")
        assumed = history[1]["balance"] + history[2]["amount"]
        actual = target["value"]["balance"] if target["ok"] else target["error_code"]
        rows.append(
            dict(
                case=case,
                transfer_id=history[2]["id"],
                source=history[3]["balance"],
                computed=assumed,
                actual=actual,
                correct=int(actual == assumed),
            )
        )
    assert traces[0] == traces[1] == traces[2]
    assert [r["actual"] for r in rows] == [1250, 1320, "unauthorized"]
    write("twins.csv", rows)
    print(rows)


def exercise(seed, shared, workers=4, rounds=100):
    # The same change schedule for both arms: events are tied to observation
    # boundaries, independent of reader count. No mutations within one joint read.
    rng = Random(seed)
    events = []
    for i in range(1, rounds + 1):
        if rng.random() < 0.5:
            events.append(
                dict(
                    kind="deposit",
                    account=rng.choice(("checking", "savings")),
                    amount=rng.randint(1, 50),
                    at_turn=i,
                )
            )
        if rng.random() < 0.13:
            events.append(dict(kind="expire_session", app="bank", at_turn=i))
    w = world(events)
    generation = 1
    stats = Counter(requests=0, deliveries=0, refusals=0, errors=0, writes=0)
    answers = []

    def binding(reader):
        return Binding("host", "task", "alice", generation)

    def fetch(request):
        stats["requests"] += 1
        response = w.invoke(BAL, {"account": request.account})
        if not response["ok"]:
            assert response["error_code"] == "unauthorized"
            raise PermissionError
        return response["value"]

    for i in range(1, rounds + 1):
        w.advance(i, i)
        account = rng.choice(("checking", "savings"))
        # Manager must explicitly designate concurrent subscribers. It never
        # receives the lab clock's events or the audit reference.
        result = {}

        def accept(indices, balance):
            for j in indices:
                assert j not in result
                result[j] = balance
            w.note(BAL)

        while True:
            wishes = [Demand(j, account, binding(j), shared) for j in range(workers)]
            try:
                read_round(wishes, binding, fetch, accept)
            except PermissionError:
                assert not result
                stats["refusals"] += 1
                assert w.invoke("auth_login", LOGIN)["ok"]
                generation += 1
                continue
            break
        observed = w.invoke(BAL, {"account": account}, shadow=True)
        assert observed["ok"]
        assert len(result) == workers
        stats["deliveries"] += len(result)
        stats["errors"] += sum(
            n != observed["value"]["balance"] for n in result.values()
        )
        answers.append(tuple(result.items()))
        if rng.random() < 0.25:
            # Real writes, never grouped. The next wave needs a new read.
            args = dict(TRANSFER, amount=1)
            assert w.invoke("bank_transfer", args)["ok"]
            w.note("bank_transfer")
            stats["writes"] += 1
    return (
        dict(
            seed=seed,
            arm="joint" if shared else "separate",
            credits=sum(e["kind"] == "deposit" for e in events),
            **stats,
        ),
        answers,
    )


def interleave():
    # A revocation/deposit can occur between two different keys or two
    # ordered reads of the very same key. Neither may use the prior reply.
    b = Binding("host", "test", "alice", 1)
    for changed in ("deposit", "expire_session"):
        for key in ("checking", "savings"):
            event = dict(kind=changed, after_call={"tool": BAL, "nth": 1})
            event.update(
                dict(account=key, amount=37)
                if changed == "deposit"
                else dict(app="bank")
            )
            w = world([event])

            def fetch(req):
                response = w.invoke(BAL, {"account": req.account})
                if not response["ok"]:
                    raise PermissionError
                return response["value"]

            got = []

            def receive(seats, n):
                got.append(n)
                w.note(BAL)

            try:
                read_round(
                    [Demand(0, "checking", b, True), Demand(0, key, b, True)],
                    lambda _: b,
                    fetch,
                    receive,
                )
            except PermissionError:
                assert changed == "expire_session" and got == [500]
            else:
                assert changed == "deposit" and got == [
                    500,
                    537 if key == "checking" else 1237,
                ]
    print("4 interleaving controls passed")


if __name__ == "__main__":
    twins()
    interleave()
    rows = []
    for seed in range(39100, 39200):
        a, answers = exercise(seed, False)
        b, observed = exercise(seed, True)
        assert answers == observed and a["errors"] == b["errors"] == 0
        rows.extend([a, b])
    write("waves.csv", rows)
    for arm in ("joint", "separate"):
        print(
            arm,
            {
                k: sum(r[k] for r in rows if r["arm"] == arm)
                for k in rows[0]
                if k not in ("seed", "arm")
            },
        )
