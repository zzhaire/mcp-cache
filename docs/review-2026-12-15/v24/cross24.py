"""Separate Lab tasks with decisions simultaneously pending before first dispatch."""

from unittest.mock import patch
from pathlib import Path
import sys, subprocess
from stress17 import st
from runner22 import adapt, final19, check
from run24 import planner
import pressure24


def make(label):
    if label.startswith("gate-"):
        from branch24 import fixture

        return fixture(label[5:], 59310)
    if label.startswith("siblings"):
        return pressure24.make(label.split("-")[1], 58001)
    t = st.fixture("quiet", 57001)
    t["id"] = "pending-" + label
    t["parallel"] = [[1, 2]]
    t["agents"] = t["agents"][:3]
    t["turns"] = t["turns"][:3]
    t["gold"] = t["gold"][:3]
    t["expected"]["answers"] = t["expected"]["answers"][:3]
    events = {
        "deposit": dict(
            kind="deposit",
            account="checking",
            amount=37,
            after_call=dict(tool="bank_get_balance", nth=2),
        ),
        "category": dict(
            kind="catalog_update",
            behavior={"category_codes": True},
            after_call=dict(tool="shop_get_item", nth=4),
        ),
        "expire": dict(
            kind="expire_session",
            app="shop",
            after_call=dict(tool="shop_get_item", nth=4),
        ),
        "price": dict(
            kind="set_price",
            sku="sku-pen",
            price=17,
            after_call=dict(tool="shop_get_price", nth=1),
        ),
        "stock": dict(
            kind="set_stock",
            sku="sku-pen",
            stock=31,
            after_call=dict(tool="shop_get_stock", nth=1),
        ),
    }
    if label != "quiet":
        t["events"].append(events[label])
    for i in (1, 2):
        t["turns"][i] += " Also tell me the current price and stock of sku-pen."
        g = t["gold"][i]
        g["steps"] = g["steps"][-1:]
        for field in ("price", "stock"):
            g["steps"][0].append(
                {
                    "name": "shop_get_" + field,
                    "arguments": {"sku": "sku-pen"},
                    "as": field,
                }
            )
            g["answer"] += "; " + field + " {" + field + "[" + field + "]}"
        category = (
            ("O-07", "H-12") if label == "category" and i == 2 else ("office", "home")
        )
        vals = list(category) + [
            537 if i == 2 and label == "deposit" else 500,
            0.9,
            17 if i == 2 and label == "price" else 2.5,
            31 if i == 2 and label == "stock" else 100,
        ]
        t["expected"]["answers"][i] = dict(
            turn=i,
            contains=vals,
            labels=dict(
                zip(
                    map(str, vals), ["Pen", "Lamp", "checking", "EUR", "price", "stock"]
                )
            ),
        )
    return t


def run(mode, out):
    out.mkdir(exist_ok=True, parents=True)
    launch = subprocess.Popen
    label = None

    def cases(part):
        nonlocal label
        for label in (
            ["quiet", "category", "expire", "deposit", "price", "stock"]
            + ["siblings-" + k for k in pressure24.KINDS]
            + ["gate-" + k for k in ("zero", "buy", "expensive", "both", "after")]
        ):
            t = make(label)
            yield "spot", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", label, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-cross.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        with planner(sys.argv[1]):
            run(sys.argv[1], Path(sys.argv[2]))
