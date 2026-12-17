"""Offline counterfactuals only. No mutations or grading data in Host planning."""

from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys, json, re
from causal23 import replay, flatten, check, write
from plan24 import ITEM, STOCK, PRICE, BAL, ACCOUNTS, LIST
from exp_core.lab.world import LabWorld


def trace(ops):
    # No credentials on disk. Compare public non-token observations in memory.
    return [
        (
            i,
            c["name"],
            c["arguments"],
            c["error"],
            c["text"] if c["name"] != "auth_login" else None,
        )
        for i, c in ops
    ]


def one(t, r, ops, j, idx):
    i, c = ops[j]
    n = c["name"]
    d = json.loads(c["text"])
    before = (
        dict(at_turn=i) if not j or ops[j - 1][0] != i else dict(after_call=idx[j - 1])
    )
    after = dict(after_call=idx[j])
    sku = c["arguments"]["sku"]
    if n == ITEM:
        code = d["category"] in LabWorld.CATEGORY_CODES.values()
        pair = [
            dict(kind="catalog_update", behavior=dict(category_codes=b))
            for b in (not code, code)
        ]
    else:
        field = "price" if n == PRICE else "stock"
        unit = 100 if d.get("unit") == "cents" else 1
        val = d[field] if unit == 1 else d[field] / unit
        pair = [
            dict(kind="set_" + field, sku=sku, **{field: x}) for x in (val + 73, val)
        ]
    pair[0].update(before)
    pair[1].update(after)
    other = deepcopy(t)
    other.setdefault("events", []).extend(pair)
    try:
        w, rr = replay(other)
    except (KeyError, ValueError, IndexError, TypeError):
        return (0, 0, 0, 0, 0, 0)
    p, q = trace(ops), trace(flatten(rr))
    same = bool(
        len(p) == len(q)
        and p[:j] == q[:j]
        and p[j + 1 :] == q[j + 1 :]
        and p[j][:-1] == q[j][:-1]
        and p[j][-1] != q[j][-1]
        and all(
            r[k] == rr[k]
            for k in (
                "final_state",
                "write_attempts",
                "fault_hits",
                "writes",
                "requests",
                "errors",
            )
        )
        and all(any(e.items() <= x.items() for x in w.applied_events) for e in pair)
    )
    changed = rr["answers"][i] != r["answers"][i]
    live = rr["oracle"].get("overlay", {}).get("success", False) and not w.oracle(
        r["answers"], rr["served"]
    ).get("overlay", {}).get("success", True)
    # Distinct check: persist a change through the turn boundary for overlay tasks.
    boundary = single = False
    if t.get("overlay") and not t.get("parallel"):
        held = deepcopy(t)
        held.setdefault("events", []).append(pair[0])
        if i + 1 < len(t["turns"]):
            held["events"].append(
                {
                    **{k: v for k, v in pair[1].items() if k != "after_call"},
                    "at_turn": i + 1,
                }
            )
        wt, rt = replay(held)
        old = wt.oracle(r["answers"], rt["served"]).get("overlay", {})
        new = rt["oracle"].get("overlay", {})
        boundary = (
            new.get("success")
            and old.get("verdict") == "fail"
            and r["answers"][i] != rt["answers"][i]
            and r["writes"] == rt["writes"]
            and r["fault_hits"] == rt["fault_hits"]
            and trace(ops)[:j] == trace(flatten(rt))[:j]
        )
        held_trace = trace(flatten(rt))
        single = (
            boundary
            and len(held_trace) == len(p)
            and p[j][:-1] == held_trace[j][:-1]
            and p[j][-1] != held_trace[j][-1]
            and p[j + 1 :] == held_trace[j + 1 :]
        )
    return tuple(
        map(
            int,
            (
                same,
                changed,
                same and changed,
                same and changed and live,
                bool(boundary),
                bool(single),
            ),
        )
    )


def drop(t, r, ops, j, idx):
    i, c = ops[j]
    n = c["name"]
    # Route stress: discard one unused unaliased listing, leave all other decisions unchanged.
    # Try to perturb the first later user-facing observation.
    if not any(
        c["name"] == n and "as" not in c for step in t["gold"][i]["steps"] for c in step
    ):
        return None
    for z in range(j + 1, len(ops)):
        a, b = ops[z]
        if b["error"] or b["name"] not in (ITEM, STOCK, PRICE, BAL):
            continue
        val = json.loads(b["text"])
        if b["name"] == BAL:
            e = dict(kind="deposit", account=b["arguments"]["account"], amount=37)
        elif b["name"] == ITEM:
            e = dict(
                kind="catalog_update",
                behavior=dict(
                    category_codes=val["category"]
                    not in LabWorld.CATEGORY_CODES.values()
                ),
            )
        else:
            f = "stock" if b["name"] == STOCK else "price"
            e = dict(kind="set_" + f, sku=b["arguments"]["sku"], **{f: val[f] + 37})
        e["after_call"] = idx[j]
        test = deepcopy(t)
        test.setdefault("events", []).append(e)
        variant = deepcopy(test)
        seq = [
            (step, call)
            for g in variant["gold"]
            for step in g["steps"]
            for call in step
            if call["name"] == n
        ]
        step, entry = seq[idx[j]["nth"] - 1]
        if "as" in entry:
            return None
        step.remove(entry)
        try:
            w, ref = replay(test)
            v, short = replay(variant)
        except (KeyError, ValueError, IndexError, TypeError):
            continue
        if not any(e.items() <= x.items() for x in w.applied_events):
            continue
        changed = (
            ref["answers"][a] != short["answers"][a]
            and ref["answers"][a] != r["answers"][a]
        )
        if not changed:
            continue
        live = (
            ref["oracle"].get("overlay", {}).get("success", False)
            and w.oracle(short["answers"], ref["served"])
            .get("overlay", {})
            .get("verdict")
            == "fail"
        )
        ref_at = next(
            x["applied_at"] for x in w.applied_events if e.items() <= x.items()
        )
        sub_at = next(
            (x["applied_at"] for x in v.applied_events if e.items() <= x.items()), None
        )
        clean = deepcopy(variant)
        assert clean["events"].pop() == e
        _, unchanged = replay(clean)
        return dict(
            difference=1,
            event=e["kind"],
            timing=(
                "absent"
                if sub_at is None
                else ("later" if sub_at["step"] > ref_at["step"] else "same_step")
            ),
            reference_turn=ref_at["turn"],
            short_turn=sub_at["turn"] if sub_at else "",
            no_shock_match=int(
                unchanged["answers"] == r["answers"]
                and unchanged["writes"] == r["writes"]
            ),
            ref_pass=int(ref["oracle"]["success"]),
            own_pass=int(short["oracle"]["success"]),
            target=b["name"],
            turn=a,
            overlay=int(live),
            local_overlay=int(short["oracle"].get("overlay", {}).get("success", False)),
            saved=ref["requests"] - short["requests"],
        )
    return dict(
        difference=0,
        event="",
        timing="",
        reference_turn="",
        short_turn="",
        no_shock_match="",
        ref_pass="",
        own_pass="",
        target="",
        turn=-1,
        overlay=0,
        local_overlay=0,
        saved="",
    )


def scan(root):
    pulse = []
    routing = []
    flow = []
    budget = []
    for part in ("checks", "extra"):
        for s, k, t in check.cases(part):
            if s == "probe":
                continue
            w, r = replay(t)
            assert r["oracle"]["success"]
            ops = flatten(r)
            budget.append(
                dict(
                    suite=s,
                    case=k,
                    cold=1,
                    commits=len(r["writes"]),
                    principals=len(
                        {
                            c["arguments"]["app"]
                            for _, c in ops
                            if c["name"] == "auth_login" and not c["error"]
                        }
                    ),
                    currencies=len(
                        {
                            c["arguments"]["currency"]
                            for _, c in ops
                            if c["name"] == "ref_get_rate" and not c["error"]
                        }
                    ),
                )
            )
            count = Counter()
            idx = []
            for i, c in ops:
                n = c["name"]
                count[n] += 1
                idx.append(dict(tool=n, nth=count[n]))
            for j, (i, c) in enumerate(ops):
                n = c["name"]
                if c["error"]:
                    continue
                info = dict(
                    suite=s,
                    case=k,
                    parallel=int(bool(t.get("parallel"))),
                    tool=n,
                    nth=idx[j]["nth"],
                    at=i,
                )
                if n in (STOCK, PRICE, ITEM):
                    same, changed, both, live, boundary, single = one(t, r, ops, j, idx)
                    pulse.append(
                        dict(
                            **info,
                            isolated=same,
                            answer=changed,
                            witness=both,
                            overlay=live,
                            boundary=boundary,
                            single=single,
                        )
                    )
                if n in (LIST, ACCOUNTS):
                    row = drop(t, r, ops, j, idx)
                    if row is not None:
                        routing.append(dict(**info, **row))
            for i, g in enumerate(t["gold"]):
                steps = [c for step in g["steps"] for c in step]
                for c in steps:
                    if c["name"] not in (BAL, PRICE, STOCK, ITEM):
                        continue
                    alias = c.get("as", "_")
                    shown = "{" + alias + "[" in g["answer"]
                    guarded = any(
                        re.search(r"\b" + re.escape(alias) + r"\[", e.get("if", ""))
                        or e.get("if_error") == alias
                        for e in steps
                    )
                    conjunction = any(
                        " and " in e.get("if", "") and alias + "[" in e["if"]
                        for e in steps
                    )
                    flow.append(
                        dict(
                            suite=s,
                            case=k,
                            at=i,
                            tool=c["name"],
                            output=int(shown),
                            predicate=int(guarded),
                            conjunction=int(conjunction),
                            conditional=int("if_error" in c or "if" in c),
                        )
                    )
        for f, rows in [
            ("pulse", pulse),
            ("removal", routing),
            ("flow", flow),
            ("required", budget),
        ]:
            rows and write(root / (f + ".csv"), rows)


if __name__ == "__main__":
    scan(Path(sys.argv[1]))
