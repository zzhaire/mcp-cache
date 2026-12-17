"""Conservative, closed grammar experiment: a rejected conjunction needs no second test.
No access to templates, reference actions, events or expected answers at planning time.
"""

import re
from plan24 import Plan, STOCK, PRICE


class Branch(Plan):
    def __init__(self, text, tools, mode, stats, roster):
        super().__init__(text, tools, mode, stats, roster)
        self.target = None
        self.empty = False
        # Only support the unambiguous form. Unrecognised language fails closed.
        m = re.fullmatch(
            r"Check stock for (sku-[a-z0-9-]+) first\. Order one if it is in stock and costs at most [1-9][0-9]*(?:\.[0-9]{1,2})?\. Report only the stock you saw\.",
            text,
        )
        if m and {PRICE, STOCK} <= tools:
            self.target = m[1]

    def before(self, calls, a):
        if self.empty and len(calls) == 1:
            self.empty = False
            c = calls[0]
            if (
                c["name"] == PRICE
                and c["arguments"] == {"sku": self.target}
                and set(c) == {"name", "arguments", "as"}
            ):
                self.stats["direct"] += 1
                return []
        return calls

    def after(self, calls, values):
        self.empty = False
        if self.target and len(calls) == len(values) == 1:
            c, v = calls[0], values[0]
            self.empty = (
                c["name"] == STOCK
                and c["arguments"] == {"sku": self.target}
                and isinstance(v, dict)
                and v.get("sku") == self.target
                and type(v.get("stock")) is int
                and v["stock"] == 0
            )
        return calls, values, []


def fixture(kind, seed):
    from stress17 import st

    t = st.fixture("quiet", seed)
    t["id"] = f"branch-{kind}-{seed}"
    sku = "sku-pen"
    n = 0 if kind in ("zero", "after", "both") else 1 + seed % 19
    price = 2 if kind != "expensive" else 11
    t["initial"]["shop"]["items"][sku].update(stock=n, price=price)
    t["turns"] = [
        t["turns"][0].split(" Tell me")[0],
        f"Check stock for {sku} first. Order one if it is in stock and costs at most 5. Report only the stock you saw.",
    ]
    login = t["gold"][0]["steps"][0]
    stock = {"name": STOCK, "arguments": {"sku": sku}, "as": "s"}
    read = {"name": PRICE, "arguments": {"sku": sku}, "as": "p"}
    buy = {
        "name": "shop_place_order",
        "arguments": {"sku": sku, "quantity": 1},
        "if": "s[stock] > 0 and p[price] <= 5",
    }
    t["gold"] = [
        dict(steps=[login], answer="Signed in."),
        dict(steps=[[stock], [read], [buy]], answer="stock {s[stock]}"),
    ]
    t["agents"] = t["agents"][:2]
    order = (
        [dict(tool="shop_place_order", arguments=buy["arguments"])]
        if n > 0 and price <= 5
        else []
    )
    t["expected"] = dict(answers=[dict(turn=1, contains=[n])], write_log=order)
    if kind == "both":
        t["turns"][1] = t["turns"][1].replace("only the stock", "the stock and price")
        t["gold"][1]["answer"] += " price {p[price]}"
        t["expected"]["answers"][0]["contains"].append(price)
    if kind == "after":
        t["events"].append(
            dict(
                kind="set_stock", sku=sku, stock=23, after_call=dict(tool=PRICE, nth=1)
            )
        )
        t["turns"].append(f"How many {sku} are in stock now?")
        t["agents"].append(t["agents"][0])
        t["gold"].append(dict(steps=[[stock]], answer="stock {s[stock]}"))
        t["expected"]["answers"].append(dict(turn=2, contains=[23]))
    return t
