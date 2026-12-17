"""Use only exported counts and hashes. Never merge extra probes into the 90."""

from pathlib import Path
import sys, csv

ROOT = Path(__file__).resolve().parent
MAIN = ("checks", "extra", "transfer")
EDGES = ("edges", "collections", "twins", "mixed")
MODES = (
    "ordered",
    "compact",
    "paced",
    "bound",
    "confirm",
    "guarded",
    "minimal",
    "selected",
    "retained",
    "dual",
)
SHOCK = ("ordered", "bound", "guarded", "minimal", "selected", "retained", "dual")
END = ("ordered", "bound", "confirm", "retained", "dual")


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def save(p, rows):
    with p.open("w") as f:
        w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def load(root):
    cases = []
    truth = []
    for mode in MODES + ("late", "dispatch"):
        parts = list(MAIN if mode in MODES else ["transfer"])
        if mode not in ("compact", "late", "dispatch"):
            parts += list(EDGES)
        if mode in SHOCK:
            parts.append("shock")
        parts.append("win")
        for part in parts:
            data = read(root / f"{mode}-{part}.csv")
            if part == "win" and mode in ("compact", "paced", "late"):
                data = data[:8]
            assert (
                len(data)
                == dict(
                    checks=47,
                    extra=32,
                    transfer=18,
                    edges=17,
                    collections=4,
                    twins=9,
                    mixed=8,
                    shock=10,
                    win=8 if mode in ("compact", "paced", "late") else 10,
                )[part]
            ), (part, mode, len(data))
            cases.extend(dict(part=part, **r) for r in data)
        rows = read(root / f"truth-{mode}.csv")
        if mode in ("compact", "paced", "late"):
            rows = rows[:8]
        truth.extend(rows)
        if mode in END:
            truth.extend(read(root / "boundary" / f"truth-{mode}.csv"))
    save(root / "cases.csv", cases)
    save(root / "playback.csv", truth)
    pairs = [
        r
        for m in ("retained", "bound", "dual")
        for r in read(root / "pair" / f"truth-{m}.csv")
    ]
    save(root / "last-read.csv", pairs)


def tally(rows, k):
    return sum(int(r[k]) for r in rows)


def index(rows):
    d = {(x["suite"], x["case"]): x for x in rows}
    assert len(d) == len(rows) == 90
    return d


def ratio(rows, k="passed"):
    return f"{tally(rows,k)}/{len(rows)}" if rows else ""


def report(root):
    rows = read(root / "cases.csv")
    play = read(root / "playback.csv")
    base = index(
        [
            r
            for r in read(ROOT.parent / "v19" / "scripted.csv")
            if r["method"] == "baseline" and r["suite"] != "probe"
        ]
    )
    assert tally(base.values(), "paid") == 2369
    assert all(
        r["paid"] == r["requests"]
        and not any(
            int(r[k])
            for k in ("stale_values", "after_revocation", "audit_check_failed")
        )
        for r in rows
    )
    pairs = read(root / "last-read.csv")
    for mode in ("retained", "bound", "dual"):
        x, y = [r for r in pairs if r["mode"] == mode]
        assert x["prefix"] == y["prefix"] and x["chosen"] == y["chosen"]
        assert [int(r["live_winner"]) for r in (x, y)] == [1, 0]
    comparisons = []
    results = []
    for mode in MODES + ("late", "dispatch"):
        rs = [r for r in rows if r["mode"] == mode]

        def group(*g):
            return [r for r in rs if r["part"] in g and r["suite"] != "probe"]

        data = group(*MAIN)
        if mode == "ordered":
            ordered = index(data)
        info = dict(mode=mode)
        if mode in MODES:
            d = index(data)
            assert base.keys() == d.keys()
            changes = [int(d[k]["paid"]) - int(base[k]["paid"]) for k in d]
            info.update(
                original=ratio(data),
                requests=tally(data, "paid"),
                change_vs_v16=sum(changes),
                less=sum(x < 0 for x in changes),
                equal=changes.count(0),
                more=sum(x > 0 for x in changes),
                stress=ratio([r for r in data if r["suite"] == "lab-stress"]),
                stress_requests=tally(
                    [r for r in data if r["suite"] == "lab-stress"], "paid"
                ),
            )
            info.update(
                {
                    k: tally(data, k)
                    for k in "balances m2_hits m3_hits published prefetch steps local_steps delivered_events unapplied".split()
                }
            )
            info.update(
                {
                    "diff_" + f: sum(d[k][f] != ordered[k][f] for k in d)
                    for f in "steps now event_trace fail_trace answers attempts".split()
                }
            )
            for k, x in d.items():
                comparisons.append(
                    dict(
                        mode=mode,
                        suite=k[0],
                        case=k[1],
                        v16=base[k]["paid"],
                        ordered=ordered[k]["paid"],
                        physical=x["paid"],
                        delta=int(x["paid"]) - int(base[k]["paid"]),
                        passed=x["passed"],
                    )
                )
        t = [x for x in play if x["mode"] == mode]
        regular = [x for x in t if not x["case"].startswith("end_")]
        assert [(int(x["paid"]), x["raw_pass"]) for x in regular] == [
            (int(x["paid"]), x["passed"]) for x in group("win")
        ]
        info.update(
            transfer=tally(group("transfer"), "paid"),
            old21=ratio(group("edges", "collections")),
            twins=ratio(group("twins")),
            old4=ratio(group("win")[:4]),
            mixed=ratio(group("mixed")),
            directory=ratio(group("shock")),
            raw=ratio(regular, "raw_pass"),
            at_write=ratio(regular, "live_winner"),
            untriggered_at_write=sum(int(r["event_by_write"]) == 0 for r in regular),
            extra_boundary=ratio([x for x in t if x not in regular], "live_winner"),
        )
        results.append({k: info.get(k, "") for k in results[0]} if results else info)
    for name, output in [("summary.csv", results), ("paired.csv", comparisons)]:
        if root == ROOT:
            assert read(root / name) == [
                {k: str(v) for k, v in x.items()} for x in output
            ]
        else:
            save(root / name, output)
    for r in results:
        print(
            *(
                r[f]
                for f in (
                    "mode",
                    "requests",
                    "less",
                    "more",
                    "transfer",
                    "old21",
                    "twins",
                    "old4",
                    "directory",
                    "raw",
                    "at_write",
                    "extra_boundary",
                )
            )
        )


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
    if out != ROOT:
        load(out)
    report(out)
