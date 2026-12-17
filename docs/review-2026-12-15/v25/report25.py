"""Analyze completed experiments only. No per-case selection data enters the Host."""

import csv, sys, shutil
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent
MODES = "pilot survey adjacent diverse isolate strict fenced".split()
MORE = "route repeat novel hedge".split()
PARTS = "checks extra transfer".split()
EXTRA = "edges collections twins shock mixed cross reports rotate".split()


def load(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def save(p, rs):
    with p.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rs[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rs)


def count(rs, k):
    return sum(int(x[k]) for x in rs)


def collect(src, d):
    d.mkdir(exist_ok=True, parents=True)
    cases = []
    for m in MODES + MORE:
        for part in (PARTS + EXTRA if m in MODES else ["extra"]):
            path = src / f"{m}-{part}.csv"
            cases.extend(dict(part=part, **x) for x in load(path))
    save(d / "cases.csv", cases)
    fields = "case suite passed requests paid prefetch published m2_hits m3_hits ok_bank_get_balance stale_values after_revocation audit_check_failed".split()
    save(
        d / "baseline.csv",
        [
            {k: x[k] for k in fields}
            for part in PARTS
            for x in load(src / "v16" / f"{part}-strict.csv")
            if x["suite"] != "probe"
        ],
    )
    for f in ("twins", "frontier"):
        shutil.copyfile(src / (f + ".csv"), d / (f + ".csv"))
    for f in ("pressure25", "rotate"):
        data = load(src / (f + ".csv"))
        if (src / "post" / (f + ".csv")).exists():
            data += load(src / "post" / (f + ".csv"))
        save(d / (f + ".csv"), data)


def analyze(d):
    base = load(d / "baseline.csv")
    prior = load(ROOT.parent / "v19/scripted.csv")
    old = {
        r["case"]: int(r["requests"])
        for r in prior
        if r["method"] == "baseline" and r["suite"] != "probe"
    }
    assert (
        len(base) == 90
        and count(base, "requests") == 2369
        and count(base, "passed") == 90
    )
    assert all(
        x["paid"] == x["requests"] and int(x["requests"]) == old[x["case"]]
        for x in base
    )
    ref = {
        r["case"]: r
        for r in load(ROOT.parent / "v24/cases.csv")
        if r["mode"] == "control" and r["suite"] != "probe" and r["part"] in PARTS
    }
    assert set(old) == set(ref) and count(ref.values(), "requests") == 2457
    allrows = load(d / "cases.csv")
    assert all(x["paid"] == x["requests"] for x in allrows)
    tw = load(d / "twins.csv")
    assert all(
        x["same_path"] == x["own_overlay"] == "1" for x in tw if int(x["witness"])
    )
    by_mode = {}
    summary = []
    screen = []
    diagnostics = []
    synthetic = []
    for g in ("pressure25", "rotate"):
        data = load(d / (g + ".csv"))
        for m in MODES + MORE:
            for label in sorted({x["kind"] for x in data}):
                subset = [x for x in data if x["mode"] == m and x["kind"] == label]
                assert len(subset) == len({x["seed"] for x in subset}) == 50
                synthetic.append(
                    dict(
                        group=g,
                        mode=m,
                        kind=label,
                        n=len(subset),
                        **{
                            k: count(subset, k)
                            for k in (
                                "passed",
                                "exact",
                                "same_state",
                                "same_errors",
                                "before",
                                "after",
                                "cover",
                                "directory",
                            )
                        },
                    )
                )
    for m in MODES + MORE:
        rr = [x for x in allrows if x["mode"] == m]
        extra = [x for x in rr if x["part"] == "extra"]
        assert len(extra) == 32
        skipped = [x for x in tw if x["mode"] == m]
        hit = [x for x in skipped if x["witness"] == "1"]
        screen.append(
            dict(
                mode=m,
                extra_pass=count(extra, "passed"),
                extra_cost=count(extra, "requests"),
                extra_less=1461 - count(extra, "requests"),
                groups=len(skipped),
                failed_groups=len(hit),
                impacted_cases=len({x["case"] for x in skipped}),
                failed_cases=len({x["case"] for x in hit}),
                at_risk_requests=count(hit, "delta"),
                identical_report=count(
                    [
                        r
                        for r in synthetic
                        if r["mode"] == m and r["group"] == "pressure25"
                    ],
                    "passed",
                ),
                rotating_report=count(
                    [r for r in synthetic if r["mode"] == m and r["group"] == "rotate"],
                    "passed",
                ),
            )
        )
        if m not in MODES:
            continue
        original = [x for x in rr if x["part"] in PARTS and x["suite"] != "probe"]
        by_mode[m] = {x["case"]: x for x in original}
        assert len(original) == 90 and set(by_mode[m]) == set(old)
        assert count(original, "passed") == 90 and count(original, "balances") == 798
        for x in original:
            assert all(
                x[k] == ref[x["case"]][k]
                for k in "answers event_trace attempts fail_trace steps published prefetch".split()
            )
        for part in EXTRA + ["probe"]:
            q = [
                x
                for x in rr
                if (x["suite"] == "probe" if part == "probe" else x["part"] == part)
            ]
            diagnostics.append(
                dict(
                    mode=m,
                    part=part,
                    n=len(q),
                    passed=count(q, "passed"),
                    cost=count(q, "requests"),
                    failed=" ".join(x["case"] for x in q if x["passed"] != "1"),
                )
            )
        pressure = [x for x in rr if x["part"] in EXTRA]
        assert len(pressure) == 80
        stress = [x for x in original if x["suite"] == "lab-stress"]
        assert len(stress) == 30
        metrics = {
            k: count(original, k)
            for k in "requests passed balances published prefetch m2_hits m3_hits audited_deliveries stale_values after_revocation audit_check_failed steps bound_rosters direct cover discovery".split()
        }
        summary.append(
            dict(
                mode=m,
                **metrics,
                delta=metrics["requests"] - 2369,
                stress=count(stress, "passed"),
                checks80=count(pressure, "passed"),
                saved_cases=sum(old[x["case"]] > int(x["requests"]) for x in original),
                higher_cases=sum(old[x["case"]] < int(x["requests"]) for x in original),
            )
        )
    # Offline selector allowed the best price on each question even if the underlying plan fails.
    cuts = load(d / "frontier.csv")
    paired = []
    for k, row in ref.items():
        costs = {m: int(by_mode[m][k]["requests"]) for m in MODES}
        baseline = int(row["requests"])
        charges = [x for x in cuts if x["case"] == k]
        pool = count(charges, "original")
        tight = count(charges, "required")
        assert pool == sum(
            int(row[t])
            for t in ("bank_list_accounts", "shop_list_items", "shop_get_item")
        )
        allowed = [
            m
            for m in MODES
            if all(int(by_mode[m][k][x["tool"]]) >= int(x["required"]) for x in charges)
        ]
        ok = [
            m
            for m in allowed
            if all(
                x["passed"] == x["n"]
                for x in diagnostics
                if x["mode"] == m and x["part"] != "probe"
            )
        ]
        paired.append(
            dict(
                case=k,
                suite=row["suite"],
                historical=old[k],
                control=baseline,
                **costs,
                pool=pool,
                required=tight,
                perfect=min(costs.values()),
                cut_min=min(costs[m] for m in allowed),
                screened=min([baseline] + [costs[m] for m in ok]),
                relaxed=(
                    baseline - pool + tight
                    if charges
                    else min([baseline] + list(costs.values()))
                ),
            )
        )
    for s in summary:
        print(s["mode"], s["requests"], s["checks80"])
    print(
        "N",
        len(allrows),
        "totals",
        {
            k: count(paired, k)
            for k in ("pool", "required", "perfect", "cut_min", "screened", "relaxed")
        },
    )
    return dict(
        summary=summary,
        paired=paired,
        diagnostics=diagnostics,
        screen=screen,
        synthetic=synthetic,
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        dest = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT
        collect(Path(sys.argv[1]), dest)
        for name, data in analyze(dest).items():
            save(dest / (name + ".csv"), data)
    else:
        for name, data in analyze(ROOT).items():
            assert load(ROOT / (name + ".csv")) == [
                {k: str(v) for k, v in row.items()} for row in data
            ]
