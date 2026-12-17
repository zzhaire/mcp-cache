"""Aggregate independent physical measurements, never feed selections back into tasks."""

from pathlib import Path

import sys, shutil, csv

ROOT = Path(__file__).resolve().parent
MODES = "fast confirm bracket shield plain verified".split()
CORE = "checks extra transfer".split()
OLD = "edges collections twins shock mixed cross reports rotate quote order revoke".split()
MORE = "triad payment profile".split()
PARTS = {m: CORE + OLD + MORE for m in MODES}
PARTS.update(
    fixed=["extra", "triad"],
    payguard=["transfer", "payment"],
    intent=["transfer", "payment"],
)


def read(f):
    with f.open() as fp:
        return list(csv.DictReader(fp))


def save(f, rows):
    with f.open("w") as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def count(rs, k):
    return sum(int(x[k]) for x in rs)


def collect(src, d):
    d.mkdir(exist_ok=True, parents=True)
    cases = []
    routes = []
    for m, parts in PARTS.items():
        for p in parts:
            cases.extend(dict(part=p, **r) for r in read(src / f"{m}-{p}.csv"))
            routes.extend(read(src / f"{m}-{p}-routes.csv"))
    save(d / "cases.csv", cases)
    save(d / "routes.csv", routes)
    for n in ["after", "triads", "twins", "staging"]:
        shutil.copyfile(src / f"{n}.csv", d / f"{n}.csv")


def report(d):
    cases = read(d / "cases.csv")
    routes = read(d / "routes.csv")
    ref = {
        r["case"]: r
        for r in read(ROOT.parent / "v26" / "cases.csv")
        if r["mode"] == "base" and r["part"] in CORE and r["suite"] != "probe"
    }
    old = {
        r["case"]: int(r["historical"])
        for r in read(ROOT.parent / "v26" / "paired.csv")
    }
    assert (
        len(ref) == len(old) == 90
        and count(ref.values(), "requests") == 2434
        and sum(old.values()) == 2369
    )
    index = {(r["mode"], r["part"], r["case"]): r for r in cases}
    assert len(cases) == len(index) and all(r["requests"] == r["paid"] for r in cases)
    assert all((r["mode"], r["part"], r["case"]) in index for r in routes)
    rows = []
    results = {}
    route_summary = []
    diagnostics = []
    for m, parts in PARTS.items():
        t = [r for r in cases if r["mode"] == m and r["suite"] != "probe"]
        for part in parts:
            rs = [r for r in t if r["part"] == part]
            fails = [r["case"] for r in rs if r["passed"] == "0"]
            diagnostics.append(
                dict(
                    mode=m,
                    part=part,
                    n=len(rs),
                    passed=count(rs, "passed"),
                    requests=count(rs, "requests"),
                    stale=count(rs, "stale_values"),
                    revoked=count(rs, "after_revocation"),
                    failures=" ".join(fails),
                )
            )
        if m not in MODES:
            continue
        rr = [r for r in t if r["part"] in CORE]
        prev = [r for r in t if r["part"] in OLD]
        new = [r for r in t if r["part"] in MORE]
        assert len(rr) == 90 and len(prev) == 114 and len(new) == 19 and len(t) == 223
        assert set(r["case"] for r in rr) == set(ref)
        results[m] = {r["case"]: r for r in rr}
        for r in rr:
            assert all(
                r[k] == ref[r["case"]][k]
                for k in (
                    "answers",
                    "attempts",
                    "fail_trace",
                    "event_trace",
                    "balances",
                    "published",
                    "prefetch",
                    "steps",
                )
            )
        stats = {
            k: count(rr, k)
            for k in "requests passed balances published prefetch steps m2_hits m3_hits audited_deliveries bound_rosters direct cover discovery".split()
        }
        rows.append(
            dict(
                mode=m,
                **stats,
                delta_history=stats["requests"] - 2369,
                delta_base=stats["requests"] - 2434,
                stress30=count([r for r in rr if r["suite"] == "lab-stress"], "passed"),
                prior114=count(prev, "passed"),
                new19=count(new, "passed"),
                all133=count(prev + new, "passed"),
                changed=sum(r["requests"] != ref[r["case"]]["requests"] for r in rr),
                stale=count(t, "stale_values"),
                revoked=count(t, "after_revocation"),
                audit_errors=count(t, "audit_check_failed"),
            )
        )
        active = [
            r
            for r in routes
            if r["mode"] == m and r["part"] in CORE and r["case"] in ref
        ]
        for route in sorted(set(r["route"] for r in active)):
            z = [r for r in active if r["route"] == route]
            route_summary.append(
                dict(
                    mode=m,
                    route=route,
                    cases=len(set(r["case"] for r in z)),
                    batches=len(z),
                    proposed=count(z, "proposed"),
                    planned=count(z, "planned"),
                )
            )
    paired = [
        dict(
            case=k,
            suite=v["suite"],
            historical=old[k],
            **{m: results[m][k]["requests"] for m in MODES},
        )
        for k, v in ref.items()
    ]
    assert all(p["shield"] == ref[p["case"]]["requests"] for p in paired)
    constraints = []
    for fields in [
        (),
        ("bank_list_accounts", "shop_list_items"),
        ("bank_list_accounts", "shop_list_items", "shop_get_item"),
    ]:
        amount = 0
        for k in ref:
            pool = [
                results[m][k]
                for m in MODES
                if all(results[m][k][c] == results["verified"][k][c] for c in fields)
            ]
            amount += min(int(x["requests"]) for x in pool)
        constraints.append(
            dict(
                full_count_required=",".join(fields) or "none",
                optimistic=amount,
                compared_to_2369=amount - 2369,
            )
        )
    probes = [r for r in cases if r["suite"] == "probe"]
    assert len(probes) == 7 * len(MODES) and {
        r["case"] for r in probes if r["passed"] == "0"
    } == {"no_second_read"}
    checks = []
    for n in ["triads", "after"]:
        rs = read(d / f"{n}.csv")
        key = "kind" if n == "triads" else "domain"
        for mode, grp in sorted(set((r["mode"], r[key]) for r in rs)):
            sub = [r for r in rs if r["mode"] == mode and r[key] == grp]
            assert len(sub) == (50 if n == "triads" else 4)
            fields = (
                ("passed", "exact", "state", "effects")
                if n == "triads"
                else ("exact", "state", "errors", "writes")
            )
            checks.append(
                dict(
                    test=n,
                    mode=mode,
                    scenario=grp,
                    n=len(sub),
                    same=sum(all(r[k] == "1" for k in fields) for r in sub),
                    same_answer=count(sub, "exact"),
                    before=count(sub, "before" if n == "triads" else "reference"),
                    after=count(sub, "after" if n == "triads" else "requests"),
                )
            )
    twins = read(d / "twins.csv")
    assert all(r["same_path"] == "1" for r in twins if int(r["witness"]))
    causal = []
    for m, k in sorted(set((r["mode"], r["tool"]) for r in twins)):
        sub = [r for r in twins if r["mode"] == m and r["tool"] == k]
        causal.append(
            dict(
                mode=m,
                tool=k,
                shorter_cases=len(sub),
                saved=count(sub, "delta"),
                counterexamples=count(sub, "witness"),
            )
        )
    assert any(
        r["mode"] == "verified"
        and r["all133"] == 133
        and r["passed"] == 90
        and not (r["audit_errors"] + r["revoked"] + r["stale"])
        for r in rows
    )
    print("MCP runs", len(cases))
    for r in rows:
        print(
            r["mode"],
            r["requests"],
            r["passed"],
            r["prior114"],
            r["new19"],
            r["all133"],
        )
    return dict(
        summary=rows,
        paired=paired,
        diagnostics=diagnostics,
        decisions=route_summary,
        sim=checks,
        causal=causal,
        selection=constraints,
    )


if __name__ == "__main__":
    d = Path(sys.argv[2]) if len(sys.argv) > 1 else ROOT
    if d != ROOT:
        collect(Path(sys.argv[1]), d)
    for k, rs in report(d).items():
        if d == ROOT:
            assert read(d / f"{k}.csv") == [
                {k: str(v) for k, v in r.items()} for r in rs
            ]
        else:
            save(d / f"{k}.csv", rs)
