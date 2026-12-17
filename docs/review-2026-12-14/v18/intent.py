"""Conservative first-turn compiler for the lab's English read-only vocabulary."""

import re

SKU = r"sku-[a-z0-9-]+"
ACCOUNT = r"[a-z][a-z0-9_-]*"
PREFIX = (
    r"Credentials for (?:both apps|the bank and the shop): username (\w+), password (\S+)\. "
    r"Sign in to the (bank and the shop|bank|shop)(?:\. | and | first, then )(.+)[.?]"
)
BAL = "bank_get_balance"
ITEM = dict(
    name="shop_get_item",
    category="shop_get_item",
    stock="shop_get_stock",
    price="shop_get_price",
)


def compile_read(text):
    m = re.fullmatch(PREFIX, text)
    if not m:
        return None
    user, password, scope, q = m.groups()
    apps = scope.split(" and the ")
    login = [
        dict(name="auth_login", arguments=dict(username=user, password=password, app=a))
        for a in apps
    ]
    reads = []

    def add(name, field, label, **args):
        reads.append(dict(name=name, arguments=args, field=field, label=label))

    def balance(account, extra=""):
        add(BAL, "balance", account + extra, account=account)

    def item(sku, field):
        add(ITEM[field], field, sku + " " + field, sku=sku)

    serial = q.endswith(", one request at a time")
    q = re.sub("^[Tt]ell me ", "", q.removesuffix(", one request at a time"))
    if m := re.fullmatch(
        rf"the ({ACCOUNT}) balance, then the ({ACCOUNT}) balance, then read the \1 balance again(?:: a deposit may have just arrived)?",
        q,
    ):
        serial = True
        balance(m[1], " first")
        balance(m[2])
        balance(m[1], " again")
    elif m := re.fullmatch(rf"What do ({SKU}) and ({SKU}) cost", q):
        for sku in m.groups():
            item(sku, "price")
    elif m := re.fullmatch(
        rf"Which category is ({SKU}) in(?:, and what is my ({ACCOUNT}) balance)?", q
    ):
        item(m[1], "category")
        if m[2]:
            balance(m[2])
    elif m := re.fullmatch(
        rf"How many ({SKU}) are in stock(, and do I have any orders)?", q
    ):
        item(m[1], "stock")
        if m[2]:
            add("shop_list_orders", "count", "orders")
    elif m := re.fullmatch(
        rf"the balance of the ({ACCOUNT}) and the ({ACCOUNT}) account", q
    ):
        for a in m.groups():
            balance(a)
    else:
        while q:
            if m := re.match(
                rf"(?:the|my) ({ACCOUNT}(?:, {ACCOUNT})*(?: and {ACCOUNT})?) balances?\b",
                q,
            ):
                for a in re.split(", | and ", m[1]):
                    balance(a)
            elif m := re.match(
                rf"the (stock and price|price and stock|price|name|stock|category) of ({SKU})\b( and its name)?",
                q,
            ):
                for f in m[1].split(" and "):
                    item(m[2], f)
                if m[3]:
                    item(m[2], "name")
            elif m := re.match(rf"the ({SKU}) (price|stock|category|name)\b", q):
                item(m[1], m[2])
            elif m := re.match(r"the ([A-Z]{3}) (?:exchange )?rate\b", q):
                add("ref_get_rate", "rate", m[1], currency=m[1])
            elif m := re.match("whether I have any orders", q):
                add("shop_list_orders", "count", "orders")
            else:
                return None
            q = q[m.end() :]
            if q:
                sep = re.match(r"(?:, and |, | and )(?=.)", q)
                if not sep:
                    return None
                q = q[sep.end() :]
    if not reads or any(r["name"].split("_")[0] not in apps + ["ref"] for r in reads):
        return None
    for i, r in enumerate(reads):
        r["as"] = f"v{i}"
    return dict(login=login, reads=reads, serial=serial)


def steps(plan):
    reads = [{k: r[k] for k in ("name", "arguments", "as")} for r in plan["reads"]]
    return [plan["login"]] + ([[r] for r in reads] if plan["serial"] else [reads])


def render(plan, results):
    parts = []
    for r in plan["reads"]:
        v = results.get(r["as"])
        if r["field"] == "count" and isinstance(v, list):
            parts.append(f"{len(v)} orders" if v else "no orders")
        elif (
            isinstance(v, dict)
            and "error" not in v
            and r["field"] in v
            and all(v.get(k) == arg for k, arg in r["arguments"].items())
        ):
            unit = " " + v["unit"] if "unit" in v else ""
            parts.append(f'{r["label"]} {v[r["field"]]}{unit}')
        else:
            return None
    return ", ".join(parts)
