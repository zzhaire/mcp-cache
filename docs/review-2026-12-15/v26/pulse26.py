"""Offline paired tests. No changed task is used as a benchmark or supplied to the planner."""

from causal23 import check, replay, deepcopy, flatten, Counter, json, write
from pathlib import Path
import sys

FIELDS = {
    "shop_get_item": "category",
    "shop_get_price": "price",
    "shop_get_stock": "stock",
    "bank_get_balance": "balance",
}


def change(c, before):
    n = c["name"]
    args = c["arguments"]
    v = json.loads(c["text"])[FIELDS[n]]
    if n == "shop_get_item":
        return dict(kind="catalog_update", behavior=dict(category_codes=before))
    if n == "bank_get_balance":
        return dict(
            kind="deposit", account=args["account"], amount=173 if before else -173
        )
    if n == "shop_get_price":
        return dict(kind="set_price", sku=args["sku"], price=v + 173 if before else v)
    return dict(kind="set_stock", sku=args["sku"], stock=v + 173 if before else v)


def test(t, base, ops, j, paired):
    i, c = ops[j]
    x = deepcopy(t)
    count = Counter(a["name"] for _, a in ops[:j])
    start = change(c, True)
    if j == 0 or ops[j - 1][0] != i:
        start["at_turn"] = i
    else:
        prev = ops[j - 1][1]["name"]
        start["after_call"] = dict(tool=prev, nth=count[prev])
    extras = [start]
    if paired:
        rev = change(c, False)
        rev["after_call"] = dict(tool=c["name"], nth=count[c["name"]] + 1)
        extras.append(rev)
    x.setdefault("events", []).extend(extras)
    w, r = replay(x)
    current = flatten(r)

    def norm(arr):
        return [
            (
                turn,
                y["name"],
                y["arguments"],
                y["error"],
                y["text"] if y["name"] != "auth_login" else None,
            )
            for turn, y in arr
        ]

    a, b = norm(ops), norm(current)
    identical = (
        len(a) == len(b)
        and a[:j] == b[:j]
        and a[j][:4] == b[j][:4]
        and a[j][4] != b[j][4]
        and a[j + 1 :] == b[j + 1 :]
    )
    change_answer = base["answers"][i] != r["answers"][i]
    trace = (
        base["writes"] == r["writes"]
        and base["fault_hits"] == r["fault_hits"]
        and base["requests"] == r["requests"]
    )
    overlay = (
        r["oracle"]["overlay"]["verdict"] == "pass"
        and w.oracle(base["answers"], r["served"])["overlay"]["verdict"] == "fail"
    )
    return dict(
        turn=i,
        index=j,
        tool=c["name"],
        kind="pulse" if paired else "step",
        single=int(identical),
        prefix=int(a[:j] == b[:j]),
        changed=int(change_answer),
        stable=int(trace),
        grade=int(overlay),
        events=len(w.applied_events),
    )


def run(out):
    rows = []
    for s, k, t in check.cases("extra"):
        if s != "lab-team-dev":
            continue
        assert not t.get("events")
        w, b = replay(deepcopy(t))
        ops = flatten(b)
        for j, (_, c) in enumerate(ops):
            if c["name"] not in FIELDS:
                continue
            for paired in (
                [True, False] if c["name"] != "bank_get_balance" else [False]
            ):
                rows.append(dict(case=k, **test(t, b, ops, j, paired)))
        print(k, len(rows), flush=True)
    write(out / "sensitivity.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
