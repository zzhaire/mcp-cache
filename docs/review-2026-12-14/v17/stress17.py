"""Pairs using unmodified LabWorld, normal per-read delivery audit and lab scoring."""

import copy, sys, random
from pathlib import Path
from collections import Counter
from unittest.mock import patch
import static_stress as st
from shop import Witness, Direct, ITEM, LIST, PRICE, STOCK
from deadline import attach

MODES = (
    "quiet",
    "silent",
    "mid_revoke",
    "mixed",
    "between",
    "price",
    "stock",
    "list_trigger",
)
ARMS = ("base", "class", "pair", "direct")


def sample(mode, seed):
    t = st.fixture(mode if mode in st.MODES else "quiet", seed)
    t["id"] = f"shop-{mode}-{seed}"
    rng = random.Random(seed)
    pos = rng.randrange(2, 10)
    pen = t["initial"]["shop"]["items"]["sku-pen"]
    p, s = pen["price"], pen["stock"]
    if mode == "between":
        t["events"].append(
            dict(
                kind="catalog_update",
                behavior={"category_codes": True},
                after_call=dict(tool=ITEM, nth=2 * pos + 1),
            )
        )
    if mode == "list_trigger":
        t["events"].append(
            dict(
                kind="set_stock",
                sku="sku-pen",
                stock=31,
                after_call=dict(tool=LIST, nth=1),
            )
        )
    if mode in ("price", "stock"):
        what = PRICE if mode == "stock" else STOCK
        change = {"price": 17.5} if mode == "price" else {"stock": 31}
        t["events"].append(
            dict(
                kind="set_" + mode,
                sku="sku-pen",
                after_call=dict(tool=what, nth=pos + 1),
                **change,
            )
        )
    for i, g in enumerate(t["gold"]):
        rule = t["expected"]["answers"][i]
        if mode == "between":
            keep = [
                (k, v) for k, v in rule["labels"].items() if v not in ("Pen", "Lamp")
            ]
            for j, c in enumerate(g["steps"][-1][:2]):
                name = c["as"]
                code = i > pos or (i == pos and j == 1)
                keep.append(
                    (
                        (
                            {"Pen": "O-07", "Lamp": "H-12"}[name]
                            if code
                            else {"Pen": "office", "Lamp": "home"}[name]
                        ),
                        name,
                    )
                )
            rule.update(labels=dict(keep), contains=[x for x, y in keep])
        if mode == "list_trigger" or (mode == "stock" and i >= pos):
            s = 31
        if mode == "price" and i >= pos:
            p = 17.5
        dyn = [
            dict(name=n, arguments={"sku": "sku-pen"}, **{"as": label})
            for n, label in ((PRICE, "price"), (STOCK, "stock"))
        ]
        if mode == "price":
            dyn.reverse()
        g["steps"][-1].extend(dyn)
        g["answer"] += "; price {price[price]}; stock {stock[stock]}"
        t["turns"][i] = (
            t["turns"][i][:-1]
            + "; the current price of sku-pen and the stock of sku-pen."
        )
        rule["contains"].extend([p, s])
        rule["labels"].update({str(p): "price", str(s): "stock"})
    return t


def attempt(t, arm):
    probe = Witness(arm)
    stats = Counter()
    start = Direct.start

    def begin(self, i, actor, q):
        self.question = q
        return start(self, i, actor, q)

    send = st.h.Backend.invoke
    init = st.Access.__init__

    def wire(self, name, *args, **kwargs):
        stats[name] += 1
        return send(self, name, *args, **kwargs)

    def bind(self, *a, **k):
        init(self, *a, **k)
        attach(self, stats)

    access = st.Access.call
    with (
        patch.object(st.h.Backend, "invoke", wire),
        patch.object(st.Access, "__init__", bind),
        patch.object(st, "Planner", Direct if arm == "direct" else st.Planner),
        patch.object(Direct, "start", begin),
        patch.object(
            st.Access,
            "call",
            probe.wrap(access) if arm in ("class", "pair") else access,
        ),
    ):
        r = st.simulate(copy.deepcopy(t), "shared")
    return dict(
        arm=arm,
        **{
            k: r[k]
            for k in (
                "passed",
                "requests",
                "stale_values",
                "after_revocation",
                "answers_ok",
                "verified",
                "mismatch",
                "unchecked",
            )
        },
        item=stats[ITEM],
        price=stats[PRICE],
        stock=stats[STOCK],
        directory=stats[LIST],
        balance=stats["bank_get_balance"],
        hits=sum(probe.stats.values()),
    )


def main(mode, out):
    rows = []
    for seed in range(47100, 47200):
        t = sample(mode, seed)
        for arm in ARMS:
            r = attempt(t, arm)
            if arm == "base":
                assert r["passed"] and r["answers_ok"] == 12, (seed, r)
            rows.append(dict(mode=mode, seed=seed, **r))
    st.write(out / f"risk-{mode}.csv", rows)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
