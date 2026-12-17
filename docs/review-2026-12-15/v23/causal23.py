"""Offline distinguishing tests, not a new grading rule. Do not send any traces to planners."""

from collections import Counter
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import sys, csv, json, re
from trial16 import check, local, write
from exp_core.lab import harness
from exp_core.lab.world import LabWorld
from guard import logged_out

POLICY = check.comp.runner.resolve_policy("ours", local.policy("receipts"))
TOOLS = {
    "bank_list_accounts",
    "shop_list_items",
    "shop_get_item",
    "shop_get_stock",
    "shop_get_price",
    "bank_get_balance",
    "bank_list_transfers",
    "shop_list_orders",
    "shop_get_quote",
    "shop_get_bulk_price",
}


def replay(t):
    instances = []
    orig = harness.Backend.__init__

    def capture(b, *a, **kw):
        orig(b, *a, **kw)
        instances.append(b.world)

    with patch.object(harness.Backend, "__init__", capture), logged_out():
        result = harness.run_gold(t, POLICY)
    return instances[0], result


def flatten(data):
    return [(i, x) for i, turn in enumerate(data["served"]) for x in turn]


def event(tool, op):
    a = op["arguments"]
    if tool == "bank_get_balance":
        return dict(kind="deposit", account=a["account"], amount=773)
    if tool == "shop_get_stock":
        return dict(kind="set_stock", sku=a["sku"], stock=895)
    if tool == "shop_get_price":
        return dict(kind="set_price", sku=a["sku"], price=193)
    if tool == "shop_get_item":
        return dict(kind="catalog_update", behavior=dict(category_codes=True))


def compare(t, base, ops, tool, count):
    # A single intervention. Only test points where a requested value can still change.
    uses = [i for i, (_, c) in enumerate(ops) if c["name"] == tool]
    attempts = 0
    best = None
    for n in range(len(uses), 0, -1):
        p = uses[n - 1]
        if n < count - 1 or best:
            break
        for j in range(len(ops) - 1, p, -1):
            turn, op = ops[j]
            name = op["name"]
            if op["error"] or not (e := event(name, op)):
                continue
            data = json.loads(op["text"])
            if (
                name == "shop_get_item"
                and data.get("category") not in LabWorld.CATEGORY_CODES
            ):
                continue
            e["after_call"] = dict(tool=tool, nth=n)
            trial = deepcopy(t)
            trial.setdefault("events", []).append(e)
            attempts += 1
            try:
                w, out = replay(trial)
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            ns = flatten(out)
            if len(ns) != len(ops) or any(
                (c["name"], c["arguments"]) != (d["name"], d["arguments"])
                for (_, c), (_, d) in zip(ns, ops)
            ):
                continue
            if any(
                c["text"] != d["text"]
                for (_, c), (_, d) in zip(ns[: p + 1], ops[: p + 1])
                if c["name"] != "auth_login"
            ):
                continue
            if (
                ns[j][1]["error"]
                or ns[j][1]["text"] == op["text"]
                or base["answers"][turn] == out["answers"][turn]
            ):
                continue
            if (
                out["writes"] != base["writes"]
                or out["fault_hits"] != base["fault_hits"]
            ):
                continue
            original = w.oracle(base["answers"], out["served"])
            if not any(
                x.get("after_call") == e["after_call"] and x["kind"] == e["kind"]
                for x in w.applied_events
            ):
                continue
            overlay = out["oracle"].get("overlay", {})
            # For overlay questions, compare both answers against exactly the same realised state.
            live = int(
                overlay.get("success", False)
                and not original.get("overlay", {}).get("success", True)
            )
            candidate = dict(
                trigger=n,
                target=name,
                changed_turn=turn,
                strict_overlay=live,
                trials=attempts,
            )
            if best is None or live:
                best = candidate
            if live:
                break
    if best:
        best["trials"] = attempts
        return best
    return dict(
        trigger=0, target="", changed_turn=-1, strict_overlay=0, trials=attempts
    )


def run(root):
    rows = []
    for part in ("checks", "extra"):
        for s, k, t in check.cases(part):
            if s == "probe":
                continue
            _, base = replay(t)
            assert base["oracle"]["success"]
            ops = flatten(base)
            count = Counter(
                c["name"] for _, c in ops if not c["error"] and c["name"] in TOOLS
            )
            for tool, n in sorted(count.items()):
                result = compare(t, base, ops, tool, n)
                rows.append(dict(suite=s, case=k, tool=tool, success=n, **result))
        write(root / "causal.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
