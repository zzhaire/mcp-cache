"""Counterfactual service histories, limited to observations visible to this client."""

from pathlib import Path
import random, sys
from static_stress import fixture, h, write
from shop import ITEM, STOCK, PRICE


def observe(seed, mode, changed):
    rng = random.Random(seed)
    prior = rng.randrange(2, 26)
    t = fixture("quiet", seed)
    query, signal, event = {
        "price": (PRICE, STOCK, dict(kind="set_price", sku="sku-pen", price=28)),
        "stock": (STOCK, PRICE, dict(kind="set_stock", sku="sku-pen", stock=17)),
        "category": (
            ITEM,
            ITEM,
            dict(kind="catalog_update", behavior=dict(category_codes=True)),
        ),
        "unit": (
            PRICE,
            STOCK,
            dict(kind="catalog_update", behavior=dict(price_unit="cents")),
        ),
        "permission": (ITEM, ITEM, dict(kind="expire_session", app="shop")),
    }[mode]
    nth = prior * (1 + int(query == signal)) + 1
    if changed:
        t["events"] = [dict(event, after_call=dict(tool=signal, nth=nth))]
    backend = h.Backend(t)
    w = backend.world
    credentials = {}
    transcript = []

    def tick(step):
        reply = w.advance(step, step - 1, credentials=credentials)
        transcript.append((reply["now"], reply["catalog_version"]))

    def call(n, a):
        r = backend.invoke(n, a, credentials=credentials)
        if n == "auth_login":
            credentials["shop"] = r["value"]["session"]
        notice = w.note(n, credentials=credentials)
        transcript.append((n, a, r, notice["catalog_version"]))
        return r

    tick(1)
    transcript.append(backend.list_tools(credentials))
    call("auth_login", dict(app="shop", username="alice", password="pw-alice"))
    for step in range(2, prior + 3):
        tick(step)
        call(signal, {"sku": "sku-lamp" if query == signal else "sku-pen"})
        if step < prior + 2:
            call(query, dict(sku="sku-pen"))
    history = list(transcript)
    reply = call(query, dict(sku="sku-pen"))
    return history, reply, prior


def run(out):
    rows = []
    for mode in ("price", "stock", "category", "unit", "permission"):
        for seed in range(91500, 91600):
            a, x, p = observe(seed, mode, False)
            b, y, q = observe(seed, mode, True)
            assert a == b and p == q and x != y and x["ok"]
            if mode == "permission":
                assert y["error_code"] == "unauthorized"
            else:
                assert y["ok"] and x["value"] != y["value"]
            rows.append(
                dict(
                    mode=mode,
                    seed=seed,
                    prior=p,
                    same_history=1,
                    different_next=1,
                    denied=int(not y["ok"]),
                )
            )
    write(out / "twins.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
