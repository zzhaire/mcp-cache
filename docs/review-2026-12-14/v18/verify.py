"""Check archived CSVs without any access to model logs."""

import csv, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def total(rows, k):
    return sum(int(r[k]) for r in rows)


def verify(directory):
    full = read(directory / "scripted.csv")
    new = {x["case"]: x for x in full if x["suite"] != "probe"}
    before = {
        r["case"]: r
        for r in read(HERE.parent / "v16/scripted.csv")
        if r["part"] in ("checks", "extra", "transfer") and r["arm16"] == "strict"
    }
    assert len(full) == len(before) == 97 and len(new) == 90
    assert {r["case"] for r in full if not int(r["passed"])} == {"no_second_read"}
    metrics = "ok_bank_get_balance prefetch m2_hits published passed".split()
    for r in full:
        baseline = before[r["case"]]
        assert all(r[k] == baseline[k] for k in metrics + ["requests"])
        assert r["complete"] == r["compiled"]
    assert total(new.values(), "compiled") == 26
    assert [total(new.values(), k) for k in ["requests"] + metrics] == [
        2369,
        805,
        7,
        268,
        652,
        90,
    ]
    records = read(directory / "archive.csv")
    assert len(records) == 76 and len(set(r["case"] for r in records)) == 24
    for r in full + records:
        assert r["requests"] == r["paid"]
        assert all(
            int(r[x]) == 0
            for x in ("stale_values", "after_revocation", "audit_check_failed")
        )
    summary = []
    for src in sorted(set(r["source"] for r in records)):
        rs = [r for r in records if r["source"] == src]
        targets = [new[r["case"]] for r in rs]
        for a, b in zip(rs, targets):
            assert a["complete"] == b["complete"] == "1"
            assert all(a[k] == b[k] for k in metrics + ["products", "live", "evidence"])
            assert (
                int(a["requests"]) - int(b["requests"])
                == int(a["initial"]) - int(b["initial"])
                == int(a["lists"])
            )
        summary.append(
            dict(
                source=src,
                tasks=len(rs),
                improved=sum(int(r["lists"]) > 0 for r in rs),
                first_before=total(rs, "initial"),
                first_after=total(targets, "initial"),
                full_before=total(rs, "requests"),
                full_after=total(targets, "requests"),
                products_before=total(rs, "products"),
                products_after=total(targets, "products"),
                passed=total(targets, "passed"),
            )
        )
    assert len(summary) == 4
    pressure = read(directory / "pressure.csv")
    assert len(pressure) == 1200
    groups = []
    for mode, arm in sorted(set((r["mode"], r["arm"]) for r in pressure)):
        sub = [r for r in pressure if (r["mode"], r["arm"]) == (mode, arm)]
        assert len(sub) == len(set(r["seed"] for r in sub)) == 100
        for r in sub:
            expected = (
                0
                if arm == "compiled" and mode in ("list_event", "stock_list_event")
                else 1
            )
            assert int(r["passed"]) == int(r["exact"]) == expected
            assert int(r["stale"]) == int(r["revoked"]) == 0
        groups.append(
            dict(
                mode=mode,
                arm=arm,
                n=len(sub),
                **{
                    k: total(sub, k)
                    for k in "passed exact requests stale revoked".split()
                },
            )
        )
    for name, rows in (("summary", summary), ("pressure-summary", groups)):
        if directory == HERE:
            assert read(directory / (name + ".csv")) == [
                {k: str(v) for k, v in r.items()} for r in rows
            ]
        else:
            write(directory / (name + ".csv"), rows)
    print(
        "PASS: 90 development tasks + 7 probes, 76 paired opening traces, 600 paired pressure fixtures"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        out = Path(sys.argv[1]).resolve()
        write(
            out / "scripted.csv",
            [r for f in sorted(out.glob("new-*.csv")) for r in read(f)],
        )
        write(
            out / "archive.csv",
            [
                r
                for f in sorted(out.glob("*-checks.csv"))
                if not f.name.startswith("new-")
                for r in read(f)
            ],
        )
    else:
        out = HERE
    verify(out)
