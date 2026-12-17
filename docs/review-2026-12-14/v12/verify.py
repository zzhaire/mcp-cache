"""Paired evaluation of previously recorded local MCP requests."""

import csv, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def write(name, rows):
    with (folder / name).open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if folder == ROOT:
    runs = read(folder / "scripted.csv")
else:
    runs = [
        r
        for mode in ("base", "both", "pages", "album")
        for part in (
            ("checks", "extra", "mixed", "transfer", "expiry")
            if mode in ("base", "both")
            else ("transfer",)
        )
        for r in read(folder / f"{part}-{mode}.csv")
    ]
    write("scripted.csv", runs)
base = {(r["suite"], r["case"]): r for r in runs if r["mode"] == "base"}
prior = {
    (r["suite"], r["case"]): r
    for r in read(ROOT.parent / "v11" / "scripted.csv")
    if r["variant"] == "shared"
}
assert len(runs) == 220 and len(base) == 107 and len(prior) == 105
assert len({(r["mode"], r["suite"], r["case"]) for r in runs}) == len(runs)
for r in runs:
    k = r["suite"], r["case"]
    b = base[k]
    if r["suite"] != "expiry":
        for (
            key
        ) in "requests passed balance_rpc published prefetch code_sha256 policy_sha256".split():
            assert b[key] == prior[k][key], (k, key)
    assert r["audit_measured"] == "True"
    for (
        key
    ) in "stale_values after_revocation audit_check_failed notifications header_checks fallback".split():
        assert int(r[key]) == 0, (k, key)
    for (
        key
    ) in "logical_sha steps balance_rpc public_rpc shop_list shop_detail published prefetch passed m1_hits m2_hits m3_hits m4_hits policy_sha256 code_sha256".split():
        assert r[key] == b[key], (k, key, r[key], b[key])
    delta = sum(
        int(b[x]) - int(r[x])
        for x in (
            "spotify__show_song",
            "spotify__show_playlist_library",
            "spotify__search_songs",
        )
    )
    assert delta == int(b["requests"]) - int(r["requests"])
    assert delta == int(b["audited_deliveries"]) - int(r["audited_deliveries"])
stress = read(folder / "appworld.csv")
assert len(stress) == 100 and {(int(r["round"]), r["kind"]) for r in stress} == {
    (i, m) for i in range(50) for m in ("pages", "album")
}
assert all(
    int(r["same"])
    and int(r["bulk"]) < int(r["original"])
    and int(r["changed"]) == (r["kind"] == "album")
    for r in stress
)
summary = []
subset = {r["case"] for r in runs if r["mode"] == "pages"}
assert len(subset) == 3 and subset == {r["case"] for r in runs if r["mode"] == "album"}
for scope, f in [
    ("development", lambda r: r["suite"] not in ("expiry", "probe", "mixed")),
    ("spotify", lambda r: r["case"] in subset),
    ("team", lambda r: r["suite"] == "lab-team-dev"),
    ("stress", lambda r: r["suite"] == "lab-stress"),
    ("mixed", lambda r: r["suite"] == "mixed"),
    ("probe", lambda r: r["suite"] == "probe"),
    ("expiry", lambda r: r["suite"] == "expiry"),
]:
    for mode in (
        ("base", "pages", "album", "both") if scope == "spotify" else ("base", "both")
    ):
        rows = [r for r in runs if r["mode"] == mode and f(r)]

        def total(key):
            return sum(int(r[key]) for r in rows)

        ref = sum(int(base[r["suite"], r["case"]]["requests"]) for r in rows)
        summary.append(
            dict(
                scope=scope,
                mode=mode,
                tasks=len(rows),
                passed=total("passed"),
                requests=total("requests"),
                saved=ref - total("requests"),
                saved_pct=round(100 * (1 - total("requests") / ref), 2),
                nonbalance=total("requests") - total("balance_rpc"),
                **{
                    key: total(key)
                    for key in "balance_rpc published prefetch m1_hits m2_hits m3_hits m4_hits stale_values after_revocation body_bytes steps".split()
                },
            )
        )
write("summary.csv", summary)
print("Verified", len(runs), "MCP trials and", len(stress), "AppWorld comparisons")
