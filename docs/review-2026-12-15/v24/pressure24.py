"""Exercise the same Host plan on independent synthetic cases in the local Lab."""

from copy import deepcopy
from pathlib import Path
from collections import Counter
from unittest.mock import patch
import sys
from plan24 import Plan as Stage, install_results
from plan24 import Equality as Roster
from causal23 import POLICY
from guard import logged_out
from trial16 import check, local, write
from stress17 import st
from exp_core.lab.judge import score_row


def attempt(t, mode):
    init = local.Access.__init__
    ts = local.TurnScript
    old = ts.__init__
    take = ts.next_calls
    record = ts.record
    access = None
    turns = iter(t["turns"])
    stats = Counter()
    roster = Roster()

    def capture(a, *args, **kw):
        nonlocal access
        init(a, *args, **kw)
        access = a

    def begin(script, *args, **kw):
        old(script, *args, **kw)
        script.plan = Stage(next(turns), set(access.lab_contract), mode, stats, roster)

    def before(script):
        calls = take(script)
        if not calls or script._recovering:
            return calls
        return script.plan.before(calls, access)

    def save(script, calls, results):
        ops, vals, retry = script.plan.after(calls, results)
        record(script, ops, vals)
        install_results(script)
        if retry:
            script.queue.insert(0, (retry, False))

    with (
        patch.object(local.Access, "__init__", capture),
        logged_out(),
        patch.object(ts, "__init__", begin),
        patch.object(ts, "next_calls", before),
        patch.object(ts, "record", save),
    ):
        return check.comp.harness.run_gold(deepcopy(t), POLICY), stats


KINDS = ("quiet", "before", "between", "deposit", "expire")


def make(kind, seed):
    t = st.fixture("quiet", seed)
    t["id"] = f"sibling-{kind}-{seed}"
    for key in ("sku-lamp", "sku-desk"):
        t["initial"]["shop"]["items"][key]["category"] = "office"
    pos = 3 + (5 + (seed - 58001) // 2) % 6
    balance = 500 + (seed - 58001)
    t["initial"]["bank"]["accounts"]["checking"]["balance"] = balance
    amount = 37 + (seed - 58001) % 17
    swap = seed % 2
    if kind != "quiet":
        event = dict(kind="catalog_update", behavior={"category_codes": True})
        if kind == "deposit":
            event = dict(kind="deposit", account="checking", amount=amount)
        if kind == "expire":
            event = dict(kind="expire_session", app="shop")
        if kind == "before":
            event.update(at_turn=pos)
        else:
            event.update(after_call=dict(tool="shop_get_item", nth=3 * pos + 1 + swap))
        t["events"].append(event)
    rules = []
    for i, g in enumerate(t["gold"]):
        t["turns"][i] = t["turns"][i].replace("Pen and Lamp", "Pen and Lamp and Desk")
        reads = g["steps"][-1]
        reads.insert(
            2,
            dict(name="shop_get_item", arguments={"sku": "sku-desk"}, **{"as": "Desk"}),
        )
        g["answer"] += "; Desk {Desk[category]}"
        if swap:
            reads[0], reads[2] = reads[2], reads[0]
        for j, c in enumerate(reads[:3]):
            updated = (kind == "before" and i >= pos) or (
                kind == "between" and (i > pos or i == pos and j > swap)
            )
            val = "O-07" if updated else "office"
            rules.append(dict(turn=i, contains=[val], labels={val: c["as"]}))
        val = balance + (amount if kind == "deposit" and i >= pos else 0)
        rules.append(
            dict(
                turn=i, contains=[val, 0.9], labels={str(val): "checking", "0.9": "EUR"}
            )
        )
    t["expected"]["answers"] = rules
    return t


def main(out, n):
    rows = []
    for kind in KINDS:
        for seed in range(58000, 58000 + n):
            t = make(kind, seed)
            base, _ = attempt(t, "control")
            for mode in ("control", "broad", "repeat", "strict"):
                r, c = attempt(t, mode) if mode != "control" else (base, Counter())
                rows.append(
                    dict(
                        kind=kind,
                        mode=mode,
                        seed=seed,
                        passed=int(score_row(r)["passed"]),
                        exact=int(r["answers"] == base["answers"]),
                        same_state=int(r["final_state"] == base["final_state"]),
                        projected=c["projected"],
                        requests=r["requests"],
                    )
                )
    write(out / "pressure.csv", rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]))
