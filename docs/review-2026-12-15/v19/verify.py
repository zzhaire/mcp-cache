"""Export only per-case counts and reproducible summaries. No raw trace or credentials."""

from pathlib import Path
import csv, sys
from collections import defaultdict

HERE = Path(__file__).resolve().parent
PREV = HERE.parents[1] / "review-2026-12-14"


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def total(rows, key):
    return sum(int(r[key]) for r in rows)


def save(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def select(r):
    assert r["audit_measured"] == "True" and not any(
        int(r[k])
        for k in (
            "stale_values",
            "after_revocation",
            "audit_check_failed",
            "notifications",
            "header_checks",
        )
    )
    assert r.get("paid", r["requests"]) == r["requests"]
    return {
        k: r.get(k, "")
        for k in (
            "case suite passed requests paid logical bound expired ok_bank_get_balance m1_hits m2_hits m3_hits m4_hits prefetch published audited_deliveries stale_values after_revocation audit_check_failed failures"
        ).split()
    }


def export(out):
    rows = []
    for part in ["checks", "extra", "transfer"]:
        for method, f in (
            ("baseline", f"baseline/{part}-strict"),
            ("once", f"once-{part}"),
            ("roster", f"route/once-{part}"),
            ("preserve", f"preserve-{part}"),
        ):
            for r in read(out / (f + ".csv")):
                rows.append(dict(method=method, **select(r)))
    for method in ("once", "preserve"):
        for part in ("mixed", "edges"):
            for r in read(out / f"{method}-{part}.csv"):
                rows.append(dict(method=method, **select(r)))
    for method, filename in [("once", "once-index"), ("roster", "route/once-index")]:
        for r in read(out / (filename + ".csv")):
            rows.append(dict(method=method + "-index", **select(r)))
    save(out / "scripted.csv", rows)
    save(
        out / "replay.csv",
        [r for m in ["recorded", "stop", "fill"] for r in read(out / f"stop-{m}.csv")],
    )
    save(
        out / "wire.csv",
        [
            r
            for part in ["checks", "extra", "transfer"]
            for r in read(out / f"meter-{part}.csv")
        ],
    )
    save(
        out / "witness.csv",
        [r for part in ["checks", "extra"] for r in read(out / f"witness-{part}.csv")],
    )
    rows = []
    for i in range(5):
        for method, f in [
            ("receipts", f"normal/normal{i}-receipts"),
            ("preserve", f"preserve-normal{i}"),
        ]:
            for r in read(out / (f + ".csv")):
                rows.append(dict(method=method, **select(r)))
    save(out / "mcp-pressure.csv", rows)


def verify(out):
    def report(name, rows):
        path = out / (name + ".csv")
        if out == HERE:
            assert read(path) == [{k: str(v) for k, v in r.items()} for r in rows]
        else:
            save(path, rows)

    data = read(out / "scripted.csv")

    def dev(name):
        return {
            r["case"]: r
            for r in data
            if r["method"] == name and r["suite"] not in ("probe", "mixed", "spot")
        }

    def score(rows):
        assert all(
            not int(r[k])
            for r in rows
            for k in ("stale_values", "after_revocation", "audit_check_failed")
        )
        assert all(r["requests"] == r["paid"] for r in rows if r["paid"])

    score(data)
    reference = {
        r["case"]: r
        for r in read(PREV / "v5/scripted.csv")
        if r["arm"] == "receipts" and r["suite"] not in ("probe", "mixed")
    }
    fixed = {
        r["case"]: r
        for r in read(PREV / "v16/scripted.csv")
        if r["arm16"] == "strict"
        and r["part"] in ("checks", "extra", "transfer")
        and r["suite"] != "probe"
    }
    assert len(reference) == len(fixed) == 90
    summary = []
    for m, n in [
        ("baseline", 2369),
        ("once", 2362),
        ("roster", 2314),
        ("preserve", 2458),
    ]:
        grouped = dev(m)
        rows = list(grouped.values())
        assert grouped.keys() == reference.keys() == fixed.keys()
        assert total(rows, "requests") == n and total(rows, "passed") == 90
        assert [
            total(rows, k)
            for k in "m1_hits m2_hits m3_hits m4_hits published prefetch".split()
        ] == [449, 268, 123, 0, 652, 7]
        for k, r in grouped.items():
            if m == "baseline":
                assert fixed[k]["requests"] == r["requests"]
            if m in ("once", "preserve"):
                origin = fixed[k] if m == "once" else reference[k]
                assert int(origin["requests"]) - int(r["requests"]) == int(
                    r["bound"]
                ) + (int(r["expired"]) if m == "preserve" else 0)
                assert origin["audited_deliveries"] == r["audited_deliveries"]
        for group in ("dev", "lab-stress", "lab-team-dev", "smoke-v6"):
            sub = [r for r in rows if group == "dev" or r["suite"] == group]
            summary.append(
                dict(
                    method=m,
                    group=group,
                    n=len(sub),
                    **{
                        k: total(sub, k)
                        for k in "passed requests ok_bank_get_balance m1_hits m2_hits m3_hits m4_hits published prefetch stale_values after_revocation".split()
                    },
                )
            )
        probes = [r for r in data if r["method"] == m and r["suite"] == "probe"]
        assert len(probes) == 7 and [
            r["case"] for r in probes if r["passed"] == "0"
        ] == ["no_second_read"]
    report("summary", summary)
    for m in ("preserve", "once"):
        mixed = [r for r in data if r["method"] == m and r["suite"] == "mixed"]
        assert len(mixed) == total(mixed, "passed") == 8
        trials = [r for r in data if r["method"] == m and r["suite"] == "spot"]
        assert len(trials) == 17 and [
            r["case"] for r in trials if r["passed"] == "0"
        ] == ([] if m == "preserve" else ["shop-second"])
    assert [
        r["case"] for r in data if r["method"].endswith("-index") and r["passed"] == "0"
    ] == ["route-trigger"]
    wire = read(out / "wire.csv")
    assert total(wire, "paid") == 2369
    for key, base in dev("baseline").items():
        assert total([x for x in wire if x["case"] == key], "paid") == int(
            base["requests"]
        )
    p = read(out / "pressure.csv")
    assert len(p) == total(p, "passed") == total(p, "control_passed") == 1000
    assert (
        total(p, "baseline") == 35600
        and total(p, "requests") == 29300
        and total(p, "revoked") == total(p, "stale") == 0
    )
    s = read(out / "mcp-pressure.csv")
    score(s)
    base = {r["case"]: r for r in s if r["method"] == "receipts"}
    test = {r["case"]: r for r in s if r["method"] == "preserve"}
    assert base.keys() == test.keys() and len(test) == 100 and total(s, "passed") == 200
    for key, r in test.items():
        x = base[key]
        assert all(
            r[k] == x[k]
            for k in ("passed", "audited_deliveries", "m2_hits", "published")
        )
        # The original prefetch column counts physical attempts, including retries.
        saved = int(x["prefetch"]) - int(r["prefetch"])
        if "-short-" in key:
            assert saved == 4
        elif "-rate_limit-" in key:
            assert saved in (0, 1)
        else:
            assert saved == 0
        assert int(x["requests"]) - int(r["requests"]) == int(r["bound"]) + int(
            r["expired"]
        )
    pressure = []
    for mode in sorted(set(r["mode"] for r in p)):
        a = [r for r in p if r["mode"] == mode]
        b = [r for r in test.values() if r["case"].split("-")[1] == mode]
        assert len(a) == 100 and len(b) == 10
        pressure.append(
            dict(
                mode=mode,
                local=len(a),
                local_before=total(a, "baseline"),
                local_after=total(a, "requests"),
                mcp=len(b),
                mcp_before=total([base[r["case"]] for r in b], "requests"),
                mcp_after=total(b, "requests"),
                mcp_bound=total(b, "bound"),
                mcp_expired=total(b, "expired"),
            )
        )
    report("pressure-summary", pressure)
    witnesses = read(out / "witness.csv")
    assert len(witnesses) == 1394
    ws = []
    for tool in sorted(set(r["tool"] for r in witnesses)):
        g = [r for r in witnesses if r["tool"] == tool]
        hits = sum(r["field"] == "1" or r["revocation"] == "1" for r in g)
        assert hits == len(g)
        ws.append(
            dict(
                tool=tool,
                successful=len(g),
                changed_field=total(g, "field"),
                denied=total(g, "revocation"),
                either=hits,
                repeated=total(g, "repeat"),
            )
        )
    report("witness-summary", ws)
    rs = read(out / "replay.csv")
    for m, n, c in [("recorded", 298, 9), ("stop", 280, 9), ("fill", 285, 10)]:
        g = [r for r in rs if r["method"] == m]
        score(g)
        assert len(g) == 10 and total(g, "requests") == n and total(g, "passed") == c
    print(
        "Verified four 90-task arms, pressure pairs, diagnostics, read counterexamples and replay."
    )
    print(
        "MCP pressure",
        total(base.values(), "requests"),
        total(test.values(), "requests"),
    )


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE
    if out != HERE:
        export(out)
    verify(out)
