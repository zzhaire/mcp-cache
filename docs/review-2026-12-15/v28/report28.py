"""Collect independent transport receipts. With no arguments, verify the archived tables."""

from pathlib import Path
from collections import Counter
import csv, sys
from shutil import copyfile

HERE = Path(__file__).resolve().parent
CORE = "checks extra transfer".split()
OTHERS = "cross mixed triad reports rotate edges twins collections shock quote order revoke payment profile".split()
VARIANTS = "base flight decision turn stationary segment".split()


def read(f):
    with f.open(newline="") as s:
        return list(csv.DictReader(s))


def write(f, rows):
    with f.open("w", newline="") as s:
        d = csv.DictWriter(s, list(rows[0]))
        d.writeheader()
        d.writerows(rows)


def total(rows, k):
    return sum(int(r[k]) for r in rows)


def ident(r):
    return r["part"], r["suite"], r["case"]


def collect(src, out):
    out.mkdir(exist_ok=True)
    cases = []
    wires = []
    costs = []
    windows = []
    proofs = src / "proof2"
    for v in VARIANTS:
        root = src / "strict" if v == "flight" else src
        for part in CORE + OTHERS + ["overlap"]:
            stem = v + "-" + part
            detail = read(root / (stem + "-wire.csv"))
            sends = read(root / (stem + "-http.csv"))
            results = read(root / (stem + ".csv"))
            assert len(results) == len(sends)
            n = Counter((w["suite"], w["case"]) for w in detail)
            if v == "flight":
                assert (
                    int((root / "work" / stem / (stem + "-joins.txt")).read_text()) == 0
                )
            if v == "base" and part in CORE:
                assert results == read(proofs / ("verified-" + part + ".csv"))
                costs += read(proofs / ("cost-" + part + ".csv"))
                windows += read(proofs / ("windows-" + part + ".csv"))
            for r, s in zip(results, sends):
                assert (s["variant"], s["part"], s["case"], s["suite"]) == (
                    v,
                    part,
                    r["case"],
                    r["suite"],
                )
                assert (
                    int(s["paid"])
                    == int(r["requests"])
                    == int(r["paid"])
                    == n.pop((r["suite"], r["case"]))
                )
                block = (
                    "probe"
                    if r["suite"] == "probe"
                    else (
                        "original"
                        if part in CORE
                        else "timing" if part == "overlap" else "stress"
                    )
                )
                cases.append(dict(block=block, **{**s, **r}))
            assert not n
            if part in CORE:
                wires.extend(w for w in detail if w["suite"] != "probe")
    write(out / "cases.csv", cases)
    write(out / "wire.csv", wires)
    write(out / "cost.csv", costs)
    write(out / "windows.csv", windows)
    for name in ["protocol", "public", "coverage", "vector", "synthetic"]:
        copyfile(src / (name + ".csv"), out / (name + ".csv"))


def report(out):
    rows = read(out / "cases.csv")
    assert len(rows) == len(VARIANTS) * 234
    batch = read(out / "protocol.csv")
    assert [(int(r["messages"]), int(r["http_status"])) for r in batch] == [
        (1, 200),
        (2, 400),
        (4, 400),
        (8, 400),
    ]
    vectors = read(out / "vector.csv")
    assert len(vectors) == 12 and all(
        int(r["success"]) == (r["input"] == "single") for r in vectors
    )
    synthetic = read(out / "synthetic.csv")
    assert len(synthetic) == 12 and all(
        [int(r[k]) for k in ("baseline", "same_operation", "joins", "subsequent")]
        == [8, 1, 7, 1]
        for r in synthetic
    )
    history = [
        r for r in read(HERE.parent / "v27" / "cases.csv") if r["mode"] == "verified"
    ]
    receipts = read(out / "wire.csv")
    base = {ident(r): r for r in rows if r["variant"] == "base"}
    assert len(base) == 234
    assert len(history) == 230
    for r in history:
        b = base[ident(r)]
        assert all(r[k] == b[k] for k in r), ident(r)
    lookup = Counter((r["variant"], *ident(r)) for r in receipts)
    summary = []
    compare = [
        "answers",
        "attempts",
        "event_trace",
        "fail_trace",
        "steps",
        "published",
        "prefetch",
        "balances",
        "audited_deliveries",
    ]
    for v in VARIANTS:
        for block, size in [
            ("original", 90),
            ("stress", 133),
            ("timing", 4),
            ("probe", 7),
        ]:
            group = [r for r in rows if r["variant"] == v and r["block"] == block]
            assert len(group) == len({ident(r) for r in group}) == size
            for r in group:
                assert r["requests"] == r["paid"]
                assert int(r["http"]) == sum(
                    int(r[k]) for k in ("paid", "other", "audit")
                )
                b = base[ident(r)]
                if v == "flight":
                    assert all(b[k] == r[k] for k in b if k != "variant")
                if block == "original":
                    assert lookup.pop((v, *ident(r))) == int(r["paid"])
            sums = {
                k: total(group, k)
                for k in "passed paid http audit other stale_values after_revocation audit_check_failed balances published prefetch steps audited_deliveries".split()
            }
            delta = {
                k + "_diff": sum(r[k] != base[ident(r)][k] for r in group)
                for k in compare
            }
            summary.append(dict(variant=v, block=block, cases=size, **sums, **delta))
            if block in ("original", "stress"):
                print(
                    v,
                    block,
                    *(
                        sums[k]
                        for k in (
                            "passed",
                            "paid",
                            "stale_values",
                            "after_revocation",
                            "audit_check_failed",
                        )
                    ),
                )
                if v in ("base", "flight"):
                    assert sums["passed"] == size and not any(
                        sums[k]
                        for k in (
                            "stale_values",
                            "after_revocation",
                            "audit_check_failed",
                        )
                    )
    assert not lookup
    w = [r for r in receipts if r["variant"] == "base"]
    link = {(r["case"], r["ordinal"]): r for r in w}
    assert len(link) == len(w)
    tests = read(out / "windows.csv")
    costs = read(out / "cost.csv")
    pub = read(out / "public.csv")
    assert len(costs) == 90 and total(costs, "requests") == len(w)
    assert all(int(r["changed"]) == int(r["restored"]) == 1 for r in pub)
    assert Counter((r["case"], r["tool"]) for r in pub) == Counter(
        (r["case"], r["tool"])
        for r in w
        if not r["failure"]
        and r["tool"] in {"supervisor__show_profile", "spotify__show_song"}
    )
    assert {(r["case"], r["ordinal"]) for r in tests} == {
        k
        for k, r in link.items()
        if r["kind"] == "read" and r["protected"] == "1" and not r["failure"]
    }
    for r in tests:
        item = link[r["case"], r["ordinal"]]
        assert r["tool"] == item["tool"]
        if int(r["denied"]):
            assert int(r["same_version"]) and not int(r["intervening"])
    services = read(out / "coverage.csv")
    assert total(services, "array_inputs") == total(services, "other_paths") == 0
    successes = [r for r in w if r["kind"] == "read" and not r["failure"]]
    assert Counter(
        (r["case"], r["tool"])
        for r in successes
        if r["tool"].startswith(("shop_", "bank_"))
    ) == Counter({(r["case"], r["query"]): int(r["calls"]) for r in services})
    assert len(successes) == len(
        {(r["case"], r["step"], r["logical"]) for r in successes}
    )
    reuse = []
    for scope, parts in [
        ("delivery", ("step", "logical")),
        ("step", ("step",)),
        ("turn", ("turn",)),
        ("between_barriers", ()),
    ]:
        for pool in ("all", "except_bank_balance"):
            pop = [
                r for r in successes if pool == "all" or r["tool"] != "bank_get_balance"
            ]
            counts = Counter(
                tuple(r[c] for c in ("case", "barrier", "group", *parts)) for r in pop
            )
            reuse.append(
                dict(
                    scope=scope,
                    subset=pool,
                    successes=len(pop),
                    duplicate=len(pop) - len(counts),
                    cases=len({k[0] for k, v in counts.items() if v > 1}),
                )
            )
    tallies = Counter((r["kind"], r["tool"], r["failure"]) for r in w)
    demand = [
        dict(kind=k, tool=t, error=e, count=n) for (k, t, e), n in tallies.most_common()
    ]
    bounds = []
    for c in costs:
        k = c["case"]
        sub = [r for r in tests if r["case"] == k]
        assert len(sub) == int(c["windows"]) and total(sub, "denied") == int(
            c["demonstrated"]
        )
        assert int(c["extra_live"]) == sum(
            r["tool"] == "bank_get_balance" and not int(r["denied"]) for r in sub
        )
        part = [r for r in w if r["case"] == k]
        assert len(part) == int(c["requests"])
        assert int(c["min_grants"]) <= sum(r["kind"] == "login" for r in part)
        assert int(c["versions"]) <= sum(r["kind"] == "catalog" for r in part)
        first = sum(
            int(c[f])
            for f in [
                "demonstrated",
                "extra_live",
                "versions",
                "min_grants",
                "committed",
                "logout",
                "reference_keys",
            ]
        )
        budget = first + sum(r["case"] == k for r in pub)
        assert budget <= len(part)
        bounds.append(
            dict(
                case=k,
                actual=len(part),
                excluding_public_dynamic=first,
                with_public_dynamic=budget,
                remaining=len(part) - budget,
            )
        )
    # A diagnostic upper bound on savings within these six alternatives only.
    # Selection is deliberately post-hoc and never consulted during any run.
    choices = []
    for ref in base.values():
        if ref["block"] != "original":
            continue
        candidates = [
            r
            for r in rows
            if ident(r) == ident(ref)
            and int(r["passed"])
            and all(
                r[k] == ref[k]
                for k in compare
                + ["stale_values", "after_revocation", "audit_check_failed"]
            )
        ]
        cheapest = min(candidates, key=lambda r: int(r["paid"]))
        choices.append(
            dict(
                case=ref["case"],
                baseline=ref["paid"],
                best=cheapest["paid"],
                variant=cheapest["variant"],
                eligible=len(candidates),
            )
        )
    print(
        "hindsight",
        total(choices, "best"),
        sum(r["baseline"] != r["best"] for r in choices),
    )
    print("components", {k: total(costs, k) for k in costs[0] if k != "case"})
    print("budget", {k: total(bounds, k) for k in bounds[0] if k != "case"})
    print("branches", Counter(r["trigger"] for r in tests if int(r["denied"])))
    for f, items in [
        ("summary", summary),
        ("demand", demand),
        ("budget", bounds),
        ("duplicates", reuse),
        ("hindsight", choices),
    ]:
        path = out / (f + ".csv")
        if out == HERE:
            assert read(path) == [{k: str(v) for k, v in row.items()} for row in items]
        else:
            write(path, items)


if __name__ == "__main__":
    dest = HERE
    if len(sys.argv) > 1:
        src = Path(sys.argv[1])
        dest = src / "report"
        collect(src, dest)
    report(dest)
