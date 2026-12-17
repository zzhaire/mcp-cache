"""Paired in-process fault tests. The shadow auditor only observes deliveries."""

from pathlib import Path
from unittest.mock import patch
import sys, json
from exact import encode, decode
from ours.publication import REPLACEMENTS_PREFACE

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
    policy,
)
from consume import Ready, split
from ours.publication import collect_replacements


def test(t, variant):
    plan = Planner("shared")
    old = TurnScript.next_calls
    allowed = policy("shared")["scheduler"]["overrides"]["ttl"]["client_only"][
        "public_static"
    ]
    turn = uses = 0
    audit = None
    audit0 = h.DeliveryAudit
    record = TurnScript.record
    checked = 0

    def consume(script, calls, results):
        nonlocal checked
        if variant == "exact" and calls:
            reads = {n for n, v in script.contract.items() if v.get("kind") == "read"}
            messages = [
                dict(role="tool", content=json.dumps(dict(name=c["name"], result=r)))
                for c, r in zip(calls, results, strict=True)
            ]
            if plan.host:
                items, _, _ = collect_replacements(
                    plan.host.runtime,
                    plan.host.scope_for("ref_get_rate"),
                    4096,
                    set(),
                    {},
                    question=t["turns"][turn],
                )
                if items:
                    messages.append(
                        dict(
                            role="runtime",
                            content=REPLACEMENTS_PREFACE
                            + json.dumps(items, separators=(",", ":")),
                        )
                    )
            packed, _, _ = encode(messages, reads)
            restored = decode(json.loads(json.dumps(packed)))
            assert restored == messages
            results = [
                json.loads(m["content"])["result"]
                for m in restored
                if m["role"] == "tool"
            ]
            checked += 1
        record(script, calls, results)

    def log(*a, **kw):
        nonlocal audit
        audit = audit0(*a, **kw)
        return audit

    def step(script):
        nonlocal turn, uses
        q = t["turns"][turn]
        plan.start(turn, t["agents"][turn], q)
        calls = plan.filter(old(script))
        if calls is None:
            assert not plan.pending
            turn += 1
        elif calls and plan.host and variant == "bind":
            host = plan.host
            items, _, ids = collect_replacements(
                host.runtime,
                host.scope_for("ref_get_rate"),
                4096,
                set(),
                {},
                question=q,
            )
            ready = Ready()
            ready.collect(host.runtime, items, ids)
            hits, values, calls = split(
                calls, ready.available(items), script.contract, allowed
            )
            if hits:
                assert calls  # mixed in this fixture
                for c, v in zip(hits, values, strict=True):
                    audit.referenced(c["name"], c["arguments"], v)
                uses += len(hits)
                script.record(hits, values)
        return calls

    with (
        patch.object(TurnScript, "record", consume),
        patch.object(h, "DeliveryAudit", log),
        patch.object(TurnScript, "next_calls", step),
        patch.object(Access, "call", plan.intercept(Access.call)),
    ):
        r = h.run_gold(t, POLICIES["shared"])
    d = r["delivery"]
    assert not d["check_failed"] and turn == len(t["turns"])
    return (
        dict(
            arm13=variant,
            checked=checked,
            passed=score_row(r)["passed"],
            requests=r["requests"],
            logical=r["logical_calls"],
            bound=uses,
            m2_hits=r["hits"]["M2_hits"],
            stale_values=d["stale"] + d["stale_references"],
            after_revocation=d["after_revocation"],
        ),
        r["answers"],
    )


def main(m, out):
    rows = []
    for seed in SEEDS:
        t = fixture(m, seed)
        a, original = test(t, "base")
        b, updated = test(t, "bind")
        c, recovered = test(t, "exact")
        assert (
            original == updated == recovered
            and a["requests"] == b["requests"] == c["requests"]
        )
        rows.extend(dict(mode=m, seed=seed, **r) for r in [a, b, c])
    write(out / f"risk-{m}.csv", rows)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
