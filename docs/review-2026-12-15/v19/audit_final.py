"""Validate the final physical-read adapter separately from research baselines."""

from pathlib import Path
import sys
from verify import read, save, total, select, HERE, PREV, verify


def export(out):
    rows = []
    loc = out / "done"
    for part in ("checks", "extra", "transfer", "mixed", "edges"):
        rows.extend(
            dict(part=part, **select(r)) for r in read(loc / f"preserve-{part}.csv")
        )
    save(out / "final-cases.csv", rows)
    diagnostics = []
    for name in ("edges", "collections"):
        for arm, path in [
            ("v16", out / "baseline" / f"{name}-strict.csv"),
            ("verified", loc / f"preserve-{name}.csv"),
        ]:
            diagnostics.extend(dict(method=arm, **select(r)) for r in read(path))
    save(out / "edge-pairs.csv", diagnostics)
    stress = []
    for i in range(5):
        for variant, filename in (
            ("receipts", f"normal/normal{i}-receipts"),
            ("verified", f"preserve-normal{i}"),
        ):
            stress.extend(
                dict(method=variant, **select(r))
                for r in read(loc / (filename + ".csv"))
            )
        stress.extend(
            dict(method="v16", **select(r))
            for r in read(out / "baseline" / f"normal{i}-strict.csv")
        )
    save(out / "final-server.csv", stress)
    save(out / "final-process.csv", read(loc / "pressure.csv"))


def audit(out):
    def report(filename, rows):
        if out == HERE:
            assert read(out / filename) == [
                {k: str(v) for k, v in r.items()} for r in rows
            ]
        else:
            save(out / filename, rows)

    verify(out)
    rows = read(out / "final-cases.csv")

    def safe(rs):
        assert all(
            r["paid"] == r["requests"]
            and not any(
                int(r[k])
                for k in ("stale_values", "after_revocation", "audit_check_failed")
            )
            for r in rs
        )

    safe(rows)
    diag = read(out / "edge-pairs.csv")
    safe(diag)
    for arm in ("v16", "verified"):
        group = [r for r in diag if r["method"] == arm]
        assert len(group) == len({r["case"] for r in group}) == 21
        assert {r["case"] for r in group if r["passed"] == "0"} == (
            {"shop-second", "bulk-album-late", "bulk-pages-late"}
            if arm == "v16"
            else set()
        )
    dev = [
        r
        for r in rows
        if r["part"] in ("checks", "extra", "transfer") and r["suite"] != "probe"
    ]
    assert len(dev) == total(dev, "passed") == 90
    assert len(rows) == 122 and [r["case"] for r in rows if r["passed"] == "0"] == [
        "no_second_read"
    ]
    assert len({r["case"] for r in rows if r["part"] == "edges"}) == 17
    old = {
        r["case"]: r for r in read(PREV / "v5/scripted.csv") if r["arm"] == "receipts"
    }
    v16 = {
        r["case"]: r for r in read(out / "scripted.csv") if r["method"] == "baseline"
    }
    for r in dev:
        b = old[r["case"]]
        assert int(b["requests"]) - int(r["requests"]) == int(r["bound"]) + int(
            r["expired"]
        )
        for key in (
            "passed",
            "m1_hits",
            "m2_hits",
            "m3_hits",
            "m4_hits",
            "prefetch",
            "published",
            "audited_deliveries",
        ):
            assert r[key] == b[key]
    assert (
        total(dev, "requests") == 2458
        and total(dev, "bound") == 7
        and total(dev, "expired") == 4
    )
    progress = []
    for group in ("all", "lab-stress", "lab-team-dev", "smoke-v6"):
        sub = [r for r in dev if group == "all" or r["suite"] == group]
        b = [old[r["case"]] for r in sub]
        prev = [v16[r["case"]] for r in sub]
        progress.append(
            dict(
                group=group,
                n=len(sub),
                receipts=total(b, "requests"),
                v16=total(prev, "requests"),
                verified=total(sub, "requests"),
                **{
                    k: total(sub, k)
                    for k in (
                        "passed",
                        "bound",
                        "expired",
                        "ok_bank_get_balance",
                        "published",
                        "prefetch",
                        "m2_hits",
                        "audited_deliveries",
                        "stale_values",
                        "after_revocation",
                    )
                },
            )
        )
    report("final-summary.csv", progress)
    server = read(out / "final-server.csv")
    ref = {r["case"]: r for r in server if r["method"] == "receipts"}
    new = {r["case"]: r for r in server if r["method"] == "verified"}
    strict = {r["case"]: r for r in server if r["method"] == "v16"}
    first = {
        r["case"]: r
        for r in read(out / "mcp-pressure.csv")
        if r["method"] == "preserve"
    }
    assert (
        ref.keys() == new.keys() == first.keys() == strict.keys()
        and len(new) == 100
        and len(server) == total(server, "passed") == 300
    )
    safe(new.values())
    safe(strict.values())
    for key, r in new.items():
        b = ref[key]
        assert int(strict[key]["requests"]) - int(r["requests"]) == int(r["bound"])
        for k in (
            "audited_deliveries",
            "published",
            "m1_hits",
            "m2_hits",
            "m3_hits",
            "m4_hits",
        ):
            assert r[k] == b[k] == strict[key][k]
        assert int(b["requests"]) - int(r["requests"]) == int(r["bound"]) + int(
            r["expired"]
        )
        assert int(r["requests"]) <= int(first[key]["requests"])
    proc = read(out / "final-process.csv")
    assert len(proc) == total(proc, "control_passed") == total(proc, "passed") == 1000
    assert total(proc, "stale") == total(proc, "revoked") == 0
    assert total(proc, "baseline") == 35600 and total(proc, "requests") == 26800
    summary = []
    for mode in ["all"] + sorted({r["mode"] for r in proc}):
        g = [
            r for r in new.values() if mode == "all" or r["case"].split("-")[1] == mode
        ]
        b = [ref[r["case"]] for r in g]
        first_g = [first[r["case"]] for r in g]
        h = [r for r in proc if mode == "all" or r["mode"] == mode]
        assert len(g) * 10 == len(h)
        summary.append(
            dict(
                mode=mode,
                pairs=len(g),
                mcp_control=total(b, "requests"),
                mcp_v16=total([strict[r["case"]] for r in g], "requests"),
                mcp_first=total(first_g, "requests"),
                mcp_final=total(g, "requests"),
                bound=total(g, "bound"),
                expired=total(g, "expired"),
                passed=total(g, "passed"),
                delivered=total(g, "audited_deliveries"),
                published=total(g, "published"),
                prefetch_control=total(b, "prefetch"),
                prefetch_final=total(g, "prefetch"),
                local_pairs=len(h),
                local_before=total(h, "baseline"),
                local_final=total(h, "requests"),
            )
        )
    report("final-pressure.csv", summary)
    print(summary[0])


if __name__ == "__main__":
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE
    if out != HERE:
        export(out)
    audit(out)
