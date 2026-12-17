"""Export counts only and verify both live runs and archived aggregates."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "v19"))
from verify import read, save, total

ROOT = Path(__file__).resolve().parent
PARTS = ("checks", "extra", "transfer")
MODES = ("live", "directory", "static", "private", "guard")
METRICS = "passed requests paid ok_bank_get_balance m1_hits m2_hits m3_hits m4_hits prefetch published audited_deliveries stale_values after_revocation audit_check_failed logical".split()


def export(out):
    cases = []
    wire = []
    for mode in MODES:
        for part in (*PARTS, "spot"):
            folder = out if mode == "live" and part != "spot" else out / mode
            for r in read(folder / f"preserve-{part}.csv"):
                assert (
                    r["audit_measured"] == "True"
                    and r["notifications"] == r["header_checks"] == "0"
                )
                cases.append(
                    dict(
                        mode=mode,
                        group="probe" if r["suite"] == "probe" else part,
                        **{k: r[k] for k in ["suite", "case", *METRICS]},
                    )
                )
            if part != "spot":
                wire.extend(
                    dict(mode=mode, **r) for r in read(folder / f"meter-{part}.csv")
                )
    for part, folder in (
        ("mixed", out / "guard"),
        ("edges", out / "guard"),
        ("collections", out / "guard/done"),
    ):
        for r in read(folder / f"preserve-{part}.csv"):
            cases.append(
                dict(
                    mode="guard",
                    group=part,
                    **{k: r[k] for k in ["suite", "case", *METRICS]},
                )
            )
    save(out / "cases.csv", cases)
    save(out / "wire.csv", wire)
    cert = []
    for folder in [out, out / "ref"]:
        for part in PARTS if folder == out else PARTS[:2]:
            records = read(folder / f"witness-{part}.csv")
            for r in records:
                assert r.get("matches", "1") == "1"
                cert.append(
                    {
                        k: r[k]
                        for k in (
                            "suite",
                            "case",
                            "tool",
                            "ordinal",
                            "repeat",
                            "field",
                            "revocation",
                        )
                    }
                )
            ref = read(folder / "witness" / f"preserve-{part}.csv")
            assert [(r["case"], r["requests"], r["passed"]) for r in ref] == [
                (r["case"], r["requests"], r["passed"])
                for r in read(out / f"preserve-{part}.csv")
            ]
    save(out / "sensitivity.csv", cert)


def verify(out):
    cases = read(out / "cases.csv")
    wire = read(out / "wire.csv")
    stress = read(out / "stress.csv")
    cert = read(out / "sensitivity.csv")
    old = {
        r["case"]: r
        for r in read(ROOT.parent / "v19/final-cases.csv")
        if r["part"] in PARTS and r["suite"] != "probe"
    }
    assert len(old) == 90
    assert len(cert) == len({(r["case"], r["ordinal"]) for r in cert}) == 1917
    assert all(
        r["requests"] == r["paid"] and r["audit_check_failed"] == "0" for r in cases
    )
    summary = []
    for mode in MODES:
        dev = [r for r in cases if r["mode"] == mode and r["group"] in PARTS]
        spot = [r for r in cases if r["mode"] == mode and r["group"] == "spot"]
        proc = [r for r in stress if r["mode"] == mode]
        assert len(dev) == 90 and set(old) == {r["case"] for r in dev}
        assert len(spot) == 12 and len(proc) == 1100 == len(
            {(r["case"], r["seed"]) for r in proc}
        )
        for r in dev:
            key = r["case"]
            counted = [t for t in wire if t["mode"] == mode and t["case"] == key]
            assert total(counted, "paid") == int(r["requests"])
            if mode in ("guard", "live"):
                for k in METRICS:
                    assert int(old[key][k]) - int(r[k]) == int(
                        mode == "guard"
                        and key == "m3-logout-must-not-serve"
                        and k in ("requests", "paid")
                    ), (key, k)
        summary.append(
            dict(
                mode=mode,
                n=len(dev),
                **{k: total(dev, k) for k in METRICS if k != "paid"},
                spot_n=len(spot),
                spot_pass=total(spot, "passed"),
                spot_requests=total(spot, "requests"),
                stress_n=len(proc),
                stress_pass=total(proc, "passed"),
                stress_requests=total(proc, "requests"),
                stress_stale=total(proc, "stale"),
                stress_revoked=total(proc, "revoked"),
            )
        )
    assert [
        (r["requests"], r["passed"], r["spot_pass"], r["stress_pass"]) for r in summary
    ] == [
        (2458, 90, 12, 1100),
        (2348, 90, 8, 700),
        (2162, 88, 6, 500),
        (2458, 90, 12, 1100),
        (2457, 90, 12, 1100),
    ]
    for part, n, p in [
        ("mixed", 8, 8),
        ("edges", 17, 17),
        ("collections", 4, 4),
        ("probe", 7, 6),
    ]:
        rs = [r for r in cases if r["group"] == part and r["mode"] == "guard"]
        assert len(rs) == n and total(rs, "passed") == p
        assert not (total(rs, "stale_values") + total(rs, "after_revocation"))
    measured = [r for r in wire if r["mode"] == "live"]
    assert total(measured, "paid") == 2458 and total(measured, "failed") == 52
    grouped = []
    for tool in sorted({r["tool"] for r in cert}):
        same = [r for r in cert if r["tool"] == tool]
        paid = [r for r in measured if r["tool"] == tool]
        assert total(paid, "paid") - total(paid, "failed") == len(same), tool
        blocked = [r for r in same if r["field"] == "1" or r["revocation"] == "1"]
        grouped.append(
            dict(
                tool=tool,
                success=len(same),
                repeat=total(same, "repeat"),
                field=total(same, "field"),
                revoked=total(same, "revocation"),
                either=len(blocked),
                repeated_either=total(blocked, "repeat"),
            )
        )
    assert [
        total(grouped, k) for k in ("success", "repeat", "either", "repeated_either")
    ] == [1917, 1182, 1872, 1151]
    assert [r["http"] for r in read(out / "batch.csv")] == ["200", "400", "200"]
    for name, data in (("summary", summary), ("by-tool", grouped)):
        if out == ROOT:
            assert read(out / (name + ".csv")) == [
                {k: str(v) for k, v in r.items()} for r in data
            ]
        else:
            save(out / (name + ".csv"), data)
    print(
        "OK",
        len(cases),
        "MCP runs;",
        len(stress),
        "in-process results;",
        len(cert),
        "successful reads",
    )


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
    if path != ROOT:
        export(path)
    verify(path)
