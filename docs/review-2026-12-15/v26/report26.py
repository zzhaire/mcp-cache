"""Recompute the report from unrounded per-case counters. Never used for decision-making."""

import csv, sys, shutil
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent
PRIOR = ROOT.parent / "v25"
PARTS = "checks extra transfer".split()
OLD = "edges collections twins shock mixed cross reports rotate".split()
NEW = ["quote", "order", "revoke"]
FULL = ["base", "settle", "inline"]


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def save(p, data):
    with p.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(data)


def total(rows, k):
    return sum(int(r[k]) for r in rows)


def bundle(src, d):
    d.mkdir(parents=True, exist_ok=True)
    rows = []
    for mode in FULL + ["anchor", "closed", "join", "guard", "vertical", "combined"]:
        parts = (
            PARTS + OLD + NEW
            if mode in FULL
            else ["transfer"]
            + ({"anchor": ["quote"], "closed": ["quote", "order"]}.get(mode, []))
        )
        for part in parts:
            rows.extend(dict(part=part, **r) for r in read(src / f"{mode}-{part}.csv"))
    save(d / "cases.csv", rows)
    for (
        f
    ) in (
        "pressure25 rotate pressure ordering sensitivity limits ledger missing".split()
    ):
        shutil.copyfile(src / f"{f}.csv", d / f"{f}.csv")


def compute(d):
    raw = read(d / "cases.csv")
    prior = {r["case"]: r for r in read(PRIOR / "paired.csv")}
    assert len(prior) == 90 and total(prior.values(), "historical") == 2369
    assert all(r["requests"] == r["paid"] for r in raw)
    by = {}
    for r in raw:
        k = (r["mode"], r["part"], r["case"])
        assert k not in by
        by[k] = r
    diag = []
    for mode, part in sorted({k[:2] for k in by}):
        rs = [
            r
            for r in raw
            if r["mode"] == mode and r["part"] == part and r["suite"] != "probe"
        ]
        ref = [by["base", part, r["case"]] for r in rs]
        diag.append(
            dict(
                mode=mode,
                part=part,
                n=len(rs),
                passed=total(rs, "passed"),
                requests=total(rs, "requests"),
                computed=total(rs, "cover"),
                rechecked=total(rs, "selected"),
                after_revocation=total(rs, "after_revocation"),
                same_answers=sum(r["answers"] == x["answers"] for r, x in zip(rs, ref)),
                same_events=sum(
                    r["event_trace"] == x["event_trace"] for r, x in zip(rs, ref)
                ),
                failures=" ".join(r["case"] for r in rs if not int(r["passed"])),
            )
        )
    rows = []
    for m in FULL:
        batch = [r for r in raw if r["mode"] == m and r["suite"] != "probe"]
        orig = [r for r in batch if r["part"] in PARTS]
        assert len(orig) == 90 and set(r["case"] for r in orig) == set(prior)
        assert sum(r["part"] in OLD for r in batch) == 80
        assert sum(r["part"] in NEW for r in batch) == 34
        for r in orig:
            b = by["base", r["part"], r["case"]]
            assert b["requests"] == prior[r["case"]]["fenced"]
            assert all(
                r[f] == b[f]
                for f in (
                    "answers",
                    "attempts",
                    "event_trace",
                    "fail_trace",
                    "steps",
                    "published",
                    "prefetch",
                    "balances",
                    "m2_hits",
                    "m3_hits",
                )
            )
        stats = {
            k: total(orig, k)
            for k in "requests passed balances published prefetch steps m2_hits m3_hits cover audited_deliveries stale_values after_revocation audit_check_failed".split()
        }
        rows.append(
            dict(
                mode=m,
                **stats,
                versus_history=stats["requests"] - 2369,
                stress30=total(
                    [r for r in orig if r["suite"] == "lab-stress"], "passed"
                ),
                prior80=total([r for r in batch if r["part"] in OLD], "passed"),
                new34=total([r for r in batch if r["part"] in NEW], "passed"),
                changed_vs_base=sum(
                    r["requests"] != prior[r["case"]]["fenced"] for r in orig
                ),
            )
        )
    pairs = []
    for k, v in prior.items():
        found = {
            m: int(r["paid"]) for (m, p, c), r in by.items() if c == k and p in PARTS
        }
        pairs.append(
            dict(
                case=k,
                suite=v["suite"],
                historical=v["historical"],
                **{m: found[m] for m in FULL},
                optimistic=min(int(v["cut_min"]), *found.values()),
            )
        )
    sim = []
    for f, keys, n in [
        ("pressure25", "passed exact same_state same_errors", 400),
        ("rotate", "passed exact same_state same_errors", 400),
        ("pressure", "pass_card exact state effects", 650),
        ("ordering", "passed exact state", 400),
    ]:
        result = read(d / f"{f}.csv")
        for m in sorted(set(r["mode"] for r in result)):
            take = [r for r in result if r["mode"] == m]
            assert len(take) == len(set((r["seed"], r["kind"]) for r in take)) == n
            sim.append(
                dict(
                    test=f,
                    mode=m,
                    n=n,
                    match=sum(all(r[k] == "1" for k in keys.split()) for r in take),
                    before=total(take, "before"),
                    after=total(take, "after"),
                )
            )
    gaps = read(d / "missing.csv")
    assert len({(r["case"], r["nth"]) for r in gaps}) == len(gaps) == 48
    assert all(
        r["witness"] == "1"
        and r["v16"] == prior[r["case"]]["historical"]
        and r["reference"] == prior[r["case"]]["fenced"]
        for r in gaps
    )
    assert Counter(r["event"] for r in gaps) == dict(
        deposit=35, catalog_update=9, set_price=4
    )
    limits = read(d / "limits.csv")
    cost = read(d / "ledger.csv")
    assert len(cost) == 20 and total(cost, "requests") == 1008
    assert len(limits) == 816 and all(
        r["prefix"]
        == r["same_position"]
        == r["refused"]
        == r["same_answers"]
        == r["same_writes"]
        == "1"
        for r in limits
    )
    assert all(int(r["after"]) == int(r["before"]) + 2 for r in limits)
    for t in cost:
        assert int(t["requests"]) == int(prior[t["case"]]["fenced"])
        for name in set(r["tool"] for r in limits):
            assert int(t[name]) == sum(
                r["case"] == t["case"] and r["tool"] == name for r in limits
            )
    sensitivity = read(d / "sensitivity.csv")
    assert len(sensitivity) == 924
    effects = []
    for name, kind in sorted(set((r["tool"], r["kind"]) for r in sensitivity)):
        t = [r for r in sensitivity if (r["tool"], r["kind"]) == (name, kind)]
        effects.append(
            dict(
                tool=name,
                kind=kind,
                n=len(t),
                **{
                    k: total(t, k)
                    for k in ["prefix", "changed", "stable", "single", "grade"]
                },
            )
        )
    print(
        [
            (r["mode"], r["requests"], r["passed"], r["prior80"], r["new34"])
            for r in rows
        ],
        "hindsight",
        total(pairs, "optimistic"),
    )
    return dict(summary=rows, paired=pairs, diagnostics=diag, sim=sim, effects=effects)


if __name__ == "__main__":
    d = Path(sys.argv[2]) if len(sys.argv) > 1 else ROOT
    if d != ROOT:
        bundle(Path(sys.argv[1]), d)
    for k, rs in compute(d).items():
        if d == ROOT:
            assert read(d / f"{k}.csv") == [
                {k: str(v) for k, v in r.items()} for r in rs
            ]
        else:
            save(d / f"{k}.csv", rs)
