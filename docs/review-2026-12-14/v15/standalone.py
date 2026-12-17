"""Run local stress without a shadow actor for delegated requests or answers."""

import sys
from pathlib import Path
from unittest.mock import patch
from stress14 import (
    bank,
    BANK,
    fixture,
    SEEDS,
    h,
    Planner,
    Access,
    TurnScript,
    APP,
    call,
    score_row,
    POLICIES,
    write,
)
from owned import OwnedResult, OwnedPlan
from hostplan import BAL, LIST, ACCOUNTS, CURRENCIES


def execute(t):
    host = OwnedPlan("batch")
    renderer = OwnedResult()
    routes = Planner("shared")

    def register(*a, **kw):
        routes.host = Access(*a, **kw)
        return routes.host

    next0, record0, answer0 = (
        TurnScript.next_calls,
        TurnScript.record,
        TurnScript.answer,
    )
    turn = frames = auto = rendered = integral = fallback = 0
    inspected = []
    raw = Access.call

    def observe(acc, n, a, op):
        try:
            val = raw(acc, n, a, op)
        except Exception:
            renderer.clear()
            host.finish()
            raise
        if n == BAL:
            inspected.append(a.get("account"))
        renderer.capture(n, a, val)
        return val

    def step(script):
        nonlocal turn, frames, auto, rendered, integral, fallback
        q, actor = t["turns"][turn], t["agents"][turn] if t.get("agents") else None
        frames += 1
        routes.start(turn, actor, q)
        if not hasattr(script, "inflight"):
            script.inflight = []
            script.assisted = False
            script.direct = None
            acc = routes.host
            host.begin(
                q, acc, actor, t["id"], [dict(name=n) for n in acc.lab_contract], False
            )
            renderer.begin(q, acc)
        mapping = routes.routes.get(None, {}) if routes.bind(routes.host) else {}
        action = host.decide(mapping)
        if action:
            stage, calls = action
            if stage == "directory" and host.use_routes:
                original = [
                    call(n)
                    for n, _ in host.clauses
                    if n in (ACCOUNTS, CURRENCIES, LIST)
                ]
                filtered = routes.filter(original)
                assert filtered == calls
            auto += 1
            script.delegated = True
            return calls
        answer = renderer.answer()
        if answer is not None:
            assert not routes.pending
            script.direct = answer
            rendered += 1
            integral += int(not script.assisted)
            turn += 1
            host.finish()
            renderer.clear()
            return None
        # Only the fallback reader sees the reference. Synchronize a completed prefix once.
        for actual, values in script.inflight:
            orig = next0(script)
            if (
                orig
                and any(c["name"] == LIST for c in orig)
                and not any(c["name"] == LIST for c in actual)
                and host.use_routes
            ):
                orig = [c for c in orig if c["name"] != LIST]
            assert [call(c["name"], **c["arguments"]) for c in orig] == actual
            record0(script, orig, values)
        script.inflight.clear()
        script.assisted = True
        script.delegated = False
        fallback += 1
        planned = routes.filter(next0(script))
        if planned is None:
            assert not routes.pending
            turn += 1
            host.finish()
            renderer.clear()
        return planned

    def receive(script, calls, results):
        pairs = list(zip(calls, results, strict=True))
        host.observe(
            [
                (call(c["name"], **c["arguments"]), r)
                for c, r in pairs
                if c["name"] in set(APP) | {"bank_transfer", "shop_place_order"}
            ]
        )
        if script.delegated:
            script.inflight.append((calls, results))
        else:
            record0(script, calls, results)

    def answer(script):
        return script.direct if script.direct is not None else answer0(script)

    with (
        patch.object(h, "Access", register),
        patch.object(TurnScript, "next_calls", step),
        patch.object(TurnScript, "record", receive),
        patch.object(TurnScript, "answer", answer),
        patch.object(Access, "call", routes.intercept(observe)),
    ):
        r = h.run_gold(t, POLICIES["shared"])
    assert "other" not in inspected
    assert score_row(r)["passed"], (t["id"], [x["tool"] for x in r["errors"]])
    d = r["delivery"]
    assert (
        not d["check_failed"]
        and turn == len(t["turns"])
        and frames == auto + rendered + fallback
    )
    return dict(
        passed=score_row(r)["passed"],
        requests=r["requests"],
        logical=r["logical_calls"],
        auto=auto,
        frames=frames,
        rendered=rendered,
        full_turns=integral,
        fallback=fallback,
        m2_hits=r["hits"]["M2_hits"],
        stale_values=d["stale"] + d["stale_references"],
        after_revocation=d["after_revocation"],
    )


def main(m, out):
    rows = []
    if m == "team":
        from local import check

        for suite, name, task in check.cases("extra"):
            if suite == "lab-team-dev":
                rows.append(dict(case=name, turns=len(task["turns"]), **execute(task)))
        write(out / "independent.csv", rows)
        return
    for seed in SEEDS:
        if m == "owners":
            t = bank("bank_mixed", seed)
            t["strict_ownership"] = False
        else:
            t = (bank if m in BANK else fixture)(m, seed)
        rows.append(dict(scenario=m, seed=seed, **execute(t)))
    write(out / f"risk-{m}.csv", rows)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
