"""Separate generated workloads. Test stable runs followed by changes at interior calls."""

from pathlib import Path
from unittest.mock import patch
import sys, random, subprocess
import stress25, pressure24
from route27 import Memory, Plan, ITEM, LIST, ACCOUNTS
from runner22 import check, adapt, final19
from trial16 import write
from pressure24 import score_row

KINDS = "quiet leading middle trailing pulse revoke bank shop item".split()


def fixture(kind, seed):
    t = stress25.fixture("quiet", seed)
    t["id"] = f"triad-{kind}-{seed}"
    category = random.Random(seed).choice(("home", "office"))
    coded = {"home": "H-12", "office": "O-07"}[category]
    pos = 3 + seed % 3
    shop = t["initial"]["shop"]["items"]
    names = {v["name"] for v in shop.values()}
    assert len(names) == 3
    for v in shop.values():
        v["category"] = category
    order = [c["as"] for c in t["gold"][pos]["steps"][-1] if c["name"] == ITEM]
    assert set(order) == names
    cut = {"leading": 0, "middle": 1, "trailing": 2, "pulse": 1}
    if kind in cut:
        t["events"].append(
            dict(
                kind="catalog_update",
                behavior={"category_codes": True},
                after_call=dict(tool=ITEM, nth=pos * 3 + cut[kind]),
            )
        )
        if kind == "pulse":
            t["events"].append(
                dict(
                    kind="catalog_update",
                    behavior={"category_codes": False},
                    after_call=dict(tool=ITEM, nth=pos * 3 + 2),
                )
            )
    if kind == "revoke":
        t["events"].append(
            dict(
                kind="expire_session",
                app="shop",
                after_call=dict(tool=ITEM, nth=pos * 3 + 1),
            )
        )
    if kind in ("bank", "shop", "item"):
        tool = {"bank": ACCOUNTS, "shop": LIST, "item": ITEM}[kind]
        t["events"].append(
            dict(
                kind="deposit",
                account="checking",
                amount=149,
                after_call=dict(tool=tool, nth=pos * 3 if kind == "item" else pos + 1),
            )
        )
    for ex in t["expected"]["answers"]:
        label = next(iter(ex["labels"].values()))
        i = ex["turn"]
        if label in names:
            index = i * 3 + order.index(label)
            flip = (
                kind in cut
                and index >= pos * 3 + cut[kind]
                and (kind != "pulse" or index < pos * 3 + 2)
            )
            value = coded if flip else category
        elif label == "checking" and kind in ("bank", "shop", "item") and i >= pos:
            value = t["initial"]["bank"]["accounts"]["checking"]["balance"] + 149
        else:
            continue
        ex.update(contains=[value], labels={str(value): label})
    return t


def simulate(out, n, modes):
    rows = []
    with (
        patch.object(pressure24, "Stage", Plan),
        patch.object(pressure24, "Roster", Memory),
    ):
        for seed in range(31000, 31000 + n):
            for kind in KINDS:
                t = fixture(kind, seed)
                ref, _ = pressure24.attempt(t, "plain")
                assert score_row(ref)["passed"], (seed, kind)
                for m in modes:
                    r, stats = pressure24.attempt(t, m)
                    rows.append(
                        dict(
                            mode=m,
                            kind=kind,
                            seed=seed,
                            before=ref["requests"],
                            after=r["requests"],
                            passed=int(score_row(r)["passed"]),
                            exact=int(ref["answers"] == r["answers"]),
                            state=int(ref["final_state"] == r["final_state"]),
                            effects=int(
                                ref["writes"] == r["writes"]
                                and ref["fault_hits"] == r["fault_hits"]
                            ),
                            fallback=stats["fallback"],
                            computed=stats["cover"],
                        )
                    )
    write(out / "triads.csv", rows)


def run(mode, out):
    kind = None
    launch = subprocess.Popen

    def tasks(p):
        nonlocal kind
        for kind in KINDS:
            t = fixture(kind, 31000)
            yield "triad", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", kind, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", tasks),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-triad.csv"),
    ):
        final19.main("shock", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], 31000)
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        simulate(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])
