"""Post-run sensitivity check on an independent LabWorld. No feedback to the host."""

from collections import Counter
from pathlib import Path
from unittest.mock import patch
import sys, json
from exp_core.lab.world import LabWorld
from trial16 import check, write
from test19 import attempt
from once import BAL

ITEM, PRICE, STOCK = "shop_get_item", "shop_get_price", "shop_get_stock"
TARGETS = (
    BAL,
    ITEM,
    PRICE,
    STOCK,
    "bank_list_accounts",
    "shop_list_items",
    "shop_list_orders",
    "bank_list_transfers",
)


def apply(w, n, a):
    if n == "lab_note":
        w.note(**a)
        return None
    if n == "lab_advance":
        v = w.advance(**a)
        return (v["now"], v["catalog_version"])
    if n == "lab_list_tools":
        return w.catalog(**a)
    assert n == "invoke"
    return w.invoke(**a)


def challenge(task, trace, key, suite):
    world = LabWorld(task)

    trigger = None
    seen = set()
    answers = []
    rows = []
    for i, (n, a, v) in enumerate(trace):
        result = apply(world, n, a)
        if n == "lab_note":

            trigger = dict(
                after_call=dict(tool=a["name"], nth=world.logical[a["name"]])
            )
        if n == "lab_advance":

            trigger = dict(at_time=world.now)
        answers.append(result)
        if n != "invoke" or a["name"] not in TARGETS:
            continue
        name = a["name"]
        if result.get("ok") != v.get("ok"):
            raise ValueError(key)
        if not v.get("ok"):
            continue
        assert result["value"] == v["value"], (key, i)
        args = a["arguments"]
        signature = (name, json.dumps(args, sort_keys=True))
        repeated = int(signature in seen)
        seen.add(signature)
        app = name.split("_")[0]
        cases = {"revocation": dict(kind="expire_session", app=app)}
        if name == BAL:
            cases["field"] = dict(kind="deposit", account=args["account"], amount=31)
        if (
            name == ITEM
            and world.shop["items"][args["sku"]].get("category", "general")
            in world.CATEGORY_CODES
        ):
            cases["field"] = dict(
                kind="catalog_update",
                behavior=dict(
                    category_codes=not world.behavior.get("category_codes", False)
                ),
            )
        if name == PRICE:
            cases["field"] = dict(
                kind="set_price",
                sku=args["sku"],
                price=world.shop["items"][args["sku"]]["price"] + 13,
            )
        if name == STOCK:
            cases["field"] = dict(
                kind="set_stock",
                sku=args["sku"],
                stock=world.shop["items"][args["sku"]]["stock"] + 13,
            )
        row = dict(
            suite=suite,
            case=key,
            tool=name,
            ordinal=i,
            repeat=repeated,
            field=0,
            revocation=0,
        )
        for label, change in cases.items():
            # Synthetic adversarial copy, same tool requests through this observation.
            events = [*task.get("events", []), dict(**trigger, **change)]
            alt = LabWorld(dict(task, events=events))
            for j in range(i):
                action, arg, _ = trace[j]
                if apply(alt, action, arg) != answers[j]:
                    break
            else:
                other = apply(alt, n, a)
                if label == "field":
                    row[label] = int(other["ok"] and other["value"] != result["value"])
                else:
                    row[label] = int(other.get("error_code") == "unauthorized")
        rows.append(row)
    return rows


def gather(part, out):
    method = check.comp.runner.MCP
    raw = method.tool
    measure = check.comp.measure
    trace = []
    rows = []

    def wire(self, n, args, control=False):
        v = raw(self, n, args, control)
        if n in ("lab_advance", "lab_note", "lab_list_tools") or (
            not control and n == "invoke"
        ):
            trace.append(
                (n, json.loads(json.dumps(args)), v if n == "invoke" else None)
            )
        return v

    def test(arm, s, k, t, p):
        trace.clear()
        r = measure(arm, s, k, t, p)
        if s != "probe":
            rows.extend(challenge(t, trace, k, s))
        trace.clear()
        return r

    with patch.object(method, "tool", wire), patch.object(check.comp, "measure", test):
        attempt(part, out / "witness")
    write(out / f"witness-{part}.csv", rows)


if __name__ == "__main__":
    gather(sys.argv[1], Path(sys.argv[2]))
