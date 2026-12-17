"""Only analyze completed runs. Never send measurements back to the Host."""

from pathlib import Path
import csv, sys, shutil
from collections import Counter

ROOT = Path(__file__).resolve().parent
MODES = "control broad strict repeat products flight branch".split()
PARTS = "checks extra transfer".split()


def rows(file):
    with file.open() as handle:
        return list(csv.DictReader(handle))


def save(path, data):
    with path.open("w") as fp:
        out = csv.DictWriter(fp, fieldnames=list(data[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(data)


def total(data, field):
    return sum(int(r[field]) for r in data)


def archive(src, dest):
    all_rows = []
    for mode in MODES:
        for part in PARTS + ["cross", "mixed", "edges", "shock"]:
            f = src / f"{mode}-{part}.csv"
            if not f.exists():
                continue
            for r in rows(f):
                assert mode == r["mode"]
                all_rows.append(dict(part=part, **r))
    save(dest / "cases.csv", all_rows)
    for table in "flow pulse removal pressure required".split():
        shutil.copyfile(src / f"{table}.csv", dest / f"{table}.csv")


def summaries(dest):
    cases = rows(dest / "cases.csv")
    base = [
        r
        for r in rows(ROOT.parent / "v19/scripted.csv")
        if r["method"] == "baseline" and r["suite"] != "probe"
    ]
    historical = total(base, "requests")
    assert len(base) == 90 and historical == 2369
    assert all(r["paid"] == r["requests"] for r in cases)
    main = {}
    summ = []
    extras = []
    for mode in MODES:
        current = [r for r in cases if r["mode"] == mode]
        original = [r for r in current if r["part"] in PARTS and r["suite"] != "probe"]
        main[mode] = {r["case"]: r for r in original}
        ref = main["control"]
        assert set(main[mode]) == {r["case"] for r in base} and len(original) == 90
        assert sum(r["suite"] == "lab-stress" for r in original) == 30
        for part in ["probe", "cross", "edges", "shock", "mixed"]:
            rr = [
                r
                for r in current
                if (r["suite"] == "probe" if part == "probe" else r["part"] == part)
            ]
            if not rr:
                continue
            extras.append(
                dict(
                    mode=mode,
                    part=part,
                    n=len(rr),
                    passed=total(rr, "passed"),
                    requests=total(rr, "requests"),
                    failed_cases=" ".join(
                        r["case"] for r in rr if not int(r["passed"])
                    ),
                )
            )
        pressure = [r for r in current if r["part"] == "cross"]
        assert len(pressure) == 16
        fields = "requests passed balances auth_login prefetch published m2_hits m3_hits shop_get_item stale_values after_revocation audit_check_failed".split()
        stats = {key: total(original, key) for key in fields}
        cross_changed = sum(
            r["event_trace"]
            != next(
                x
                for x in cases
                if x["part"] == "cross"
                and x["mode"] == "control"
                and x["case"] == r["case"]
            )["event_trace"]
            for r in pressure
        )
        summ.append(
            dict(
                mode=mode,
                **stats,
                delta=stats["requests"] - historical,
                vs_control=stats["requests"] - total(ref.values(), "requests"),
                fewer=sum(
                    int(r["requests"]) < int(ref[r["case"]]["requests"])
                    for r in original
                ),
                answer_diff=sum(
                    r["answers"] != ref[r["case"]]["answers"] for r in original
                ),
                action_diff=sum(
                    any(
                        r[k] != ref[r["case"]][k]
                        for k in ("event_trace", "attempts", "fail_trace", "steps")
                    )
                    for r in original
                ),
                cross_pass=total(pressure, "passed"),
                cross_events_changed=cross_changed,
            )
        )
    paired = []
    for r in base:
        k = r["case"]
        options = {m: int(main[m][k]["requests"]) for m in MODES}
        paired.append(
            dict(
                case=k,
                suite=r["suite"],
                historical=r["requests"],
                **options,
                best_unfiltered=min(options.values()),
            )
        )
    pressure = rows(dest / "pressure.csv")
    synth = []
    for m, kind in sorted({(r["mode"], r["kind"]) for r in pressure}):
        rr = [r for r in pressure if (r["mode"], r["kind"]) == (m, kind)]
        assert len(rr) == len({r["seed"] for r in rr}) == 100
        synth.append(
            dict(
                mode=m,
                scenario=kind,
                n=len(rr),
                **{
                    k: total(rr, k)
                    for k in "passed exact same_state projected requests".split()
                },
            )
        )
    p = rows(dest / "pulse.csv")
    d = rows(dest / "removal.csv")
    r = rows(dest / "required.csv")
    flow = rows(dest / "flow.csv")
    assert (len(p), len(d), len(r)) == (478, 144, 72)
    assert all(int(x["output"]) for x in flow if int(x["conjunction"]))
    assert all(x["saved"] == "1" and x["no_shock_match"] == "1" for x in d)
    assert Counter(x["timing"] for x in d) == {"later": 110, "absent": 34}
    assert total(d, "ref_pass") == 0 and total(d, "own_pass") == 34
    assert all(x["overlay"] == x["local_overlay"] for x in d)
    assert total(d, "overlay") == 133 and total(p, "single") == 190
    assert set(x["case"] for x in r) == {
        k for k, v in ref.items() if v["part"] != "transfer"
    }
    assert (
        total(ref.values(), "requests") == 2457 and total(ref.values(), "passed") == 90
    )
    assert all(
        s["passed"] == 90 and s["answer_diff"] == s["action_diff"] == 0 for s in summ
    )
    assert all(s["cross_pass"] < 16 or s["mode"] == "control" for s in summ)
    assert [s["cross_pass"] for s in summ if s["mode"] == "control"] == [16]
    # Fixed task-level obligations and disjoint charge categories. Conditional what-if only.
    # Reconcile v20 non-control wire classifications with this run per case.
    wire = Counter()
    bank_shop = 0
    for rec in rows(ROOT.parent / "v20/wire.csv"):
        if (
            rec["mode"] != "guard"
            or rec["suite"] == "probe"
            or rec["part"] not in PARTS
        ):
            continue
        wire[rec["case"]] += int(rec["paid"])
        if rec["part"] != "transfer" and rec["tool"].startswith(("bank_", "shop_")):
            bank_shop += int(rec["paid"])
    assert wire == Counter({k: int(x["requests"]) for k, x in ref.items()})
    assert bank_shop == 1601
    budgets = []
    for tag, col, obs in [
        ("answer_trace", "witness", "overlay"),
        ("nonparallel_trace", "witness", "overlay"),
        ("overlay_only", "boundary", "overlay"),
        ("single_overlay", "single", "overlay"),
        ("no_directory", "witness", None),
    ]:
        core = [x for x in p if not (tag == "nonparallel_trace" and int(x["parallel"]))]
        parts = dict(
            transfer=sum(
                int(x["requests"]) for x in ref.values() if x["part"] == "transfer"
            ),
            balances=total(ref.values(), "balances"),
            commits=total(r, "commits"),
            first_logins=total(r, "principals"),
            cold_catalogs=total(r, "cold"),
            currencies=total(r, "currencies"),
            goods=total(core, col),
            directories=total(d, obs) if obs else 0,
        )
        cost = sum(parts.values())
        fixed_outside = sum(wire.values()) - bank_shop
        restricted = fixed_outside + sum(
            parts[k] for k in ("balances", "commits", "goods", "directories")
        )
        budgets.append(
            dict(
                assumption=tag,
                **parts,
                cost=cost,
                delta=cost - historical,
                fixed_outside=fixed_outside,
                only_bank_shop=restricted,
            )
        )
    print("per-case minimum ignoring failures", total(paired, "best_unfiltered"))
    for s in summ:
        print(
            s["mode"],
            s["requests"],
            s["cross_pass"],
            s["fewer"],
            s["answer_diff"],
            s["action_diff"],
        )
    return dict(
        summary=summ,
        paired=paired,
        diagnostics=extras,
        synthetic=synth,
        scenarios=budgets,
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        dest = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT
        dest.mkdir(parents=True, exist_ok=True)
        archive(Path(sys.argv[1]), dest)
        for name, records in summaries(dest).items():
            save(dest / (name + ".csv"), records)
    else:
        for name, records in summaries(ROOT).items():
            assert rows(ROOT / (name + ".csv")) == [
                {k: str(v) for k, v in r.items()} for r in records
            ]
