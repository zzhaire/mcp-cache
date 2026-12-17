"""Original MCP service and scorer with new local diagnostic fixtures."""

from wave17 import joint, run, check, patch, Path, sys
from stress17 import sample
from static_stress import fixture
from shop import PRICE, STOCK, ITEM
import subprocess, copy


def parallel(mode):
    t = fixture("quiet", 47100)
    t.update(
        id="shop-" + mode,
        agents=["lead", "lead", "review", "finance"],
        parallel=[[1, 2, 3]],
        turns=["Sign in to the shop as alice with password pw-alice."]
        + [
            "Tell me: the category of sku-pen, the current price of sku-pen, the stock of sku-pen."
        ]
        * 3,
    )
    login = t["gold"][0]["steps"][0][:1]
    g = dict(
        steps=[
            [
                dict(name=n, arguments=dict(sku="sku-pen"), **{"as": x})
                for n, x in ((ITEM, "i"), (PRICE, "p"), (STOCK, "s"))
            ]
        ],
        answer="category {i[category]}; price {p[price]}; stock {s[stock]}",
    )
    t["gold"] = [dict(steps=[login], answer="Signed in.")] + [
        copy.deepcopy(g) for _ in range(3)
    ]
    if mode != "wave_quiet":
        n, change = {
            "wave_stock": (STOCK, dict(kind="set_stock", sku="sku-pen", stock=37)),
            "wave_price": (PRICE, dict(kind="set_price", sku="sku-pen", price=19.5)),
            "wave_codes": (
                ITEM,
                dict(kind="catalog_update", behavior={"category_codes": True}),
            ),
            "wave_revoke": (STOCK, dict(kind="expire_session", app="shop")),
        }[mode]
        t["events"] = [dict(after_call=dict(tool=n, nth=1), **change)]
    t["expected"]["answers"] = []
    for i in (1, 2, 3):
        c = "O-07" if i > 1 and mode == "wave_codes" else "office"
        p = 19.5 if i > 1 and mode == "wave_price" else 2.5
        s = 37 if i > 1 and mode == "wave_stock" else 100
        t["expected"]["answers"].append(
            dict(
                turn=i,
                contains=[c, p, s],
                labels={str(p): "price", str(s): "stock", c: "category"},
            )
        )
    return t


def make(mode):
    return parallel(mode) if mode.startswith("wave_") else sample(mode, 47100)


def main(arm, out):
    launch = subprocess.Popen
    chosen = None

    def cases(part):
        nonlocal chosen
        if arm == "single":
            for s, k, t in check_orig("extra"):
                if s == "lab-par":
                    yield s, k, t
            return
        for m in dict(
            base=[
                "wave_quiet",
                "wave_codes",
                "wave_price",
                "wave_stock",
                "wave_revoke",
                "between",
                "mid_revoke",
                "stock",
                "price",
                "list_trigger",
            ],
            wave=[
                "wave_quiet",
                "wave_codes",
                "wave_price",
                "wave_stock",
                "wave_revoke",
            ],
            direct=["list_trigger"],
            pair=["stock", "price"],
            **{"class": ["between", "mid_revoke"]},
        )[arm]:
            chosen = m
            t = make(m)
            yield "spot", t["id"], t

    def start(cmd, *a, **kw):
        if chosen and cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--fixture", chosen, *cmd[3:]]
        return launch(cmd, *a, **kw)

    check_orig = check.cases
    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        if arm in ("wave", "single"):
            joint("parallel" if arm == "single" else "spot", out)
        else:
            run("spot", arm, out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        main(sys.argv[1], Path(sys.argv[2]))
