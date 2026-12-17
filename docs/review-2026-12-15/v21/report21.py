"""Sanity checks for the local measurements. Never import or run a candidate here."""

from pathlib import Path
import sys, csv
from collections import Counter

root = Path(__file__).resolve().parent
main = ["checks", "extra", "transfer"]
runs = {m: main + ["mixed", "edges", "collections"] for m in ("base", "full", "direct")}
for m in ("auth", "scan", "prefix", "terminal"):
    runs[m] = ["transfer"]
for m in ("base", "full", "prefix", "terminal"):
    runs[m] = runs[m] + ["twins"]

top_modes = ("linear", "rank", "rapid", "anchor")
for m in top_modes:
    runs[m] = ["transfer", "win"]
runs["joint"] = runs["direct"] + ["win"]
runs["linear"] = runs["base"] + ["win"]


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def save(p, rs):
    with p.open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rs[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rs)


def export(out):
    rows = []
    for m, parts in runs.items():
        for part in parts:
            rs = read(out / f"{m}-{part}.csv")
            for r in rs:
                r.setdefault("selected", "0")
                r.setdefault("sorted", "0")
                rows.append(dict(part=part, **r))
    save(out / "cases.csv", rows)
    save(out / "roles.csv", [r for p in main for r in read(out / f"roles-{p}.csv")])
    save(
        out / "cuts.csv",
        [r for p in main[:2] for r in read(out / f"cuts/witness-{p}.csv")],
    )


def total(rs, k):
    return sum(int(r[k]) for r in rs)


def verify(out):
    rows = read(out / "cases.csv")
    roles = read(out / "roles.csv")
    cuts = read(out / "cuts.csv")
    assert all(
        r["paid"] == r["requests"]
        and not any(
            int(r[f])
            for f in ("stale_values", "after_revocation", "audit_check_failed")
        )
        for r in rows
    )
    old = {
        r["case"]: r
        for r in read(root.parent / "v20" / "cases.csv")
        if r["mode"] == "guard" and r["group"] in main
    }
    assert len(old) == 90
    summaries = []
    for m, parts in runs.items():
        for part in parts:
            group = [r for r in rows if r["mode"] == m and r["part"] == part]
            assert (
                len(group)
                == len({r["case"] for r in group})
                == dict(
                    checks=47,
                    extra=32,
                    transfer=18,
                    edges=17,
                    collections=4,
                    twins=9,
                    mixed=8,
                    win=4,
                )[part]
            )
        selected = [r for r in rows if r["mode"] == m and r["suite"] != "probe"]
        for key, parts2 in [
            ("dev", main),
            ("transfer", ["transfer"]),
            ("diagnostic", ["edges", "collections"]),
            ("mixed", ["mixed"]),
            ("twins", ["twins"]),
            ("win", ["win"]),
        ]:
            if not set(parts2) <= set(parts):
                continue
            group = [r for r in selected if r["part"] in parts2]
            if key == "dev":
                assert len(group) == total(group, "passed") == 90
                assert {r["case"] for r in group} == set(old)
                assert (
                    total(group, "balances") == 798 and total(group, "published") == 652
                )
                assert (
                    total(group, "requests")
                    == dict(base=2457, linear=2457, full=2367, direct=2299, joint=2287)[
                        m
                    ]
                )
                if m == "base":
                    for r in group:
                        assert int(old[r["case"]]["requests"]) == int(r["requests"])
                        assert sum(
                            int(x["requests"]) for x in roles if x["case"] == r["case"]
                        ) == int(r["requests"])
            if key == "transfer":
                assert total(group, "passed") == 18
                for r in group:
                    orig = next(
                        x
                        for x in rows
                        if x["mode"] == "base" and x["case"] == r["case"]
                    )
                    if m not in top_modes and m != "joint":
                        assert orig["songs"] == r["songs"]
                if m in (*top_modes, "joint"):
                    assert total(group, "selected") == 3
                    assert total(group, "sorted") == (0 if m == "linear" else 3)
            if key == "win":
                assert total(group, "selected") == 4
                assert (
                    total(group, "passed")
                    == dict(linear=4, rank=2, anchor=3, rapid=1, joint=1)[m]
                )
                assert all(
                    r["failures"] == "committed writes"
                    for r in group
                    if r["passed"] == "0"
                )
            if key == "diagnostic":
                assert (
                    total(group, "passed")
                    == dict(full=21, linear=21, base=21, direct=19, joint=19)[m]
                )
            if key == "twins":
                assert (
                    total(group, "passed")
                    == dict(base=9, linear=9, full=3, prefix=7, terminal=8)[m]
                )
            summaries.append(
                dict(
                    mode=m,
                    group=key,
                    n=len(group),
                    **{
                        k: total(group, k)
                        for k in "passed requests balances auth_login m1_hits m2_hits m3_hits m4_hits prefetch published audited_deliveries stale_values after_revocation fallback".split()
                    },
                )
            )
    assert total(roles, "requests") == 2457
    assert len(cuts) == len({(r["case"], r["ordinal"]) for r in cuts}) == 164
    result = []
    for tool in sorted(set(r["tool"] for r in cuts)):
        rs = [r for r in cuts if r["tool"] == tool]
        other = total(
            [r for r in roles if r["tool"] == tool and r["role"] == "other_read"],
            "requests",
        )
        assert sum(int(r["requests"]) for r in roles if r["tool"] == tool) == len(rs)
        assert total(rs, "matched") >= other
        result.append(
            dict(tool=tool, count=len(rs), unbound=other, changed=total(rs, "matched"))
        )
    assert total(result, "changed") == 163
    if out == root:
        for p, rs in [("summary", summaries), ("directory", result)]:
            assert read(out / (p + ".csv")) == [
                {k: str(v) for k, v in r.items()} for r in rs
            ]
    else:
        save(out / "summary.csv", summaries)
        save(out / "directory.csv", result)
    print("Checked", len(rows), "MCP cases,", len(cuts), "four-way replays")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        out = Path(sys.argv[1])
        export(out)
        verify(out)
    else:
        verify(root)
