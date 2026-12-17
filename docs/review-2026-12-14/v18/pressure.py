"""Separate in-process experiments. No saved tasks, benchmark settings or server changed."""

from copy import deepcopy
from pathlib import Path
from random import Random
from unittest.mock import patch
import sys
import static_stress as st
from intent import compile_read, steps, render, BAL

MODES = ("deposit", "revoke", "price", "stock", "list_event", "stock_list_event")


def fixture(seed, mode):
    t = deepcopy(st.BASE)
    r = Random(seed)
    a, b = r.sample(["checking", "savings"], 2)
    x, y, z = r.sample(range(1001, 9500), 3)
    sku = r.choice(["sku-pen", "sku-lamp", "sku-desk"])
    accounts = t["initial"]["bank"]["accounts"]
    accounts[a]["balance"] = x
    accounts[b]["balance"] = y
    pen = t["initial"]["shop"]["items"][sku]
    pen.update(stock=31, price=15)
    base = t["turns"][0].split("Sign in")[0]
    q = base + "Sign in to the bank and the shop. Tell me "
    events = []

    def after(tool, **kw):
        events.append(dict(after_call=dict(tool=tool, nth=1), **kw))

    if mode in ("deposit", "revoke"):
        q += f"the {a} balance, then the {b} balance, then read the {a} balance again."
        if mode == "revoke":
            after(BAL, kind="expire_session", app="bank")
        after(BAL, kind="deposit", account=a, amount=z)
        target = f"{a} first {x}, {b} {y}, {a} again {x+z}"
        wants = [x, y, x + z]
    elif mode in ("price", "stock"):
        other = "price" if mode == "stock" else "stock"
        q += f"the {a} balance and the {other} and {mode} of {sku}."
        after("shop_get_" + other, kind="set_" + mode, sku=sku, **{mode: z})
        target = f"{a} {x}, {sku} {other} {pen[other]}, {sku} {mode} {z}"
        wants = [x, pen[other], z]
    else:
        q += f"the {a} balance and the stock of {sku}."
        if mode == "list_event":
            after("bank_list_accounts", kind="deposit", account=a, amount=z)
        else:
            after("bank_list_accounts", kind="set_stock", sku=sku, stock=z)
        val = x + z if mode == "list_event" else x
        stock = z if mode == "stock_list_event" else 31
        target = f"{a} {val}, {sku} stock {stock}"
        wants = [val, stock]
    t.update(
        id=f"read-{mode}-{seed}",
        turns=[q],
        events=events,
        faults=[],
        expected=dict(answers=[dict(turn=0, contains=wants)], write_log=[]),
    )
    return t, target


def attempt(t, target, explore):
    plan = compile_read(t["turns"][0])
    batches = steps(plan)
    if explore:
        batches.insert(1, [dict(name="bank_list_accounts", arguments={})])
    t["gold"] = [dict(steps=batches, answer="")]

    def answer(self):
        return render(plan, self.results) or "Insufficient evidence."

    with patch.object(st.TurnScript, "answer", answer):
        result = st.h.run_gold(t, st.POLICIES["shared"])
    audit = result["delivery"]
    assert not audit["check_failed"]
    return dict(
        passed=int(st.score_row(result)["passed"]),
        exact=int(result["answers"] == [target]),
        requests=result["requests"],
        stale=audit.get("stale", 0),
        revoked=audit.get("after_revocation", 0),
    )


def main(out):
    rows = []
    for mode in MODES:
        for seed in range(61100, 61200):
            for arm in ("explore", "compiled"):
                t, answer = fixture(seed, mode)
                rows.append(
                    dict(
                        mode=mode,
                        seed=seed,
                        arm=arm,
                        **attempt(t, answer, arm == "explore"),
                    )
                )
    st.write(out / "pressure.csv", rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
