"""Offline causal deletion tests. Replay four copies for each candidate directory cut."""

from pathlib import Path
import sys, witness19, final19
from exp_core.lab.world import LabWorld
from certify import observed
from guard import logged_out


def change(w, tool, args):
    if tool == "bank_get_balance":
        return dict(kind="deposit", account=args["account"], amount=73)
    if (
        tool == "shop_get_item"
        and w.shop["items"][args["sku"]].get("category", "general") in w.CATEGORY_CODES
    ):
        return dict(
            kind="catalog_update",
            behavior=dict(category_codes=not w.behavior.get("category_codes", False)),
        )
    if tool in {"shop_get_price", "shop_get_stock"}:
        key = tool.split("_")[-1]
        return dict(
            kind="set_" + key,
            sku=args["sku"],
            **{key: w.shop["items"][args["sku"]][key] + 17},
        )


def analyze(t, trace, k, s):
    world = LabWorld(t)
    rows = []
    pending = []
    for i, (n, a, v) in enumerate(trace):
        if (
            n == "invoke"
            and v["ok"]
            and a["name"]
            in ("bank_list_accounts", "shop_list_items", "ref_list_currencies")
        ):
            assert (
                trace[i + 1][0] == "lab_note" and trace[i + 1][1]["name"] == a["name"]
            )
            name = a["name"]
            row = dict(
                suite=s,
                case=k,
                tool=name,
                ordinal=i,
                nth=world.logical.get(name, 0) + 1,
                target="",
                target_ordinal=-1,
                matched=0,
            )
            pending.append(row)
            rows.append(row)
        if n == "lab_note":
            pending = [
                r for r in pending if r["tool"] != a["name"] or i == r["ordinal"] + 1
            ]
        if n == "invoke" and v["ok"] and pending:
            delta = change(world, a["name"], a["arguments"])
            if delta:
                for r in pending[:]:
                    if (
                        r["tool"] == "bank_list_accounts"
                        and a["name"] != "bank_get_balance"
                    ):
                        continue
                    event = dict(**delta, after_call=dict(tool=r["tool"], nth=r["nth"]))
                    events = [event]
                    if delta["kind"] == "catalog_update":
                        # Pulse the encoding through only the first affected item so unsupported
                        # categories elsewhere are never queried under the temporary encoding.
                        intervening = [
                            e
                            for e in trace[r["ordinal"] + 2 : i]
                            if e[0] == "invoke" and e[1]["name"] == "shop_get_item"
                        ]
                        if intervening:
                            continue
                        events.append(
                            dict(
                                kind="catalog_update",
                                behavior=dict(
                                    category_codes=world.behavior.get(
                                        "category_codes", False
                                    )
                                ),
                                after_call=dict(
                                    tool="shop_get_item",
                                    nth=world.logical.get("shop_get_item", 0) + 1,
                                ),
                            )
                        )
                    alt = dict(t, events=[*t.get("events", []), *events])

                    def replay(task, drop):
                        env = LabWorld(task)
                        return [
                            observed(env, name, args)
                            for j, (name, args, _) in enumerate(trace[: i + 1])
                            if not drop or j not in (r["ordinal"], r["ordinal"] + 1)
                        ]

                    orig, mod = replay(t, False), replay(alt, False)
                    left, right = replay(t, True), replay(alt, True)
                    if (
                        orig[: r["ordinal"] + 1] == mod[: r["ordinal"] + 1]
                        and orig[-1].get("ok")
                        and mod[-1].get("ok")
                        and orig[-1]["value"] == v["value"]
                        and orig[-1]["value"] != mod[-1]["value"]
                        and left == right
                        and left[-1] == orig[-1]
                    ):
                        r.update(target=a["name"], target_ordinal=i, matched=1)
                        pending.remove(r)
        observed(world, n, a)
    return rows


if __name__ == "__main__":
    witness19.challenge = analyze
    witness19.attempt = final19.main
    with logged_out():
        witness19.gather(sys.argv[1], Path(sys.argv[2]) / "cuts")
