"""Recalculate full physical counts and keep each diagnostic separate from the 90."""

from report22 import read, save, tally, index, MAIN
from pathlib import Path
from collections import Counter
import sys

HERE = Path(__file__).resolve().parent
PROFILES = ("intent", "head", "joint")
PARTS = dict(
    checks=47,
    extra=32,
    transfer=18,
    edges=17,
    collections=4,
    twins=9,
    mixed=8,
    shock=10,
    win=12,
)


def export(out):
    rows = []
    for m in PROFILES:
        for part, n in PARTS.items():
            data = read(out / f"{m}-{part}.csv")
            assert len(data) == n and all(r["mode"] == m for r in data)
            rows.extend(dict(part=part, **r) for r in data)
    save(out / "cases.csv", rows)
    save(
        out / "coverage.csv",
        [x for part in MAIN for x in read(out / f"cover-{part}.csv")],
    )
    save(
        out / "playback.csv",
        [x for m in PROFILES for x in read(out / f"truth-{m}.csv")],
    )
    save(
        out / "adversarial.csv",
        [
            x
            for m in (*PROFILES, "bound", "dual")
            for x in read(out / "pairs" / f"{m}-pair.csv")
        ],
    )


def audit(out):
    rows = read(out / "cases.csv")
    play = read(out / "playback.csv")
    latest = read(out / "adversarial.csv")
    cases = read(HERE.parent / "v22" / "cases.csv")
    comparison = index(
        [
            r
            for r in cases
            if r["mode"] == "ordered" and r["part"] in MAIN and r["suite"] != "probe"
        ]
    )
    baseline = index(
        [
            r
            for r in read(HERE.parent / "v19" / "scripted.csv")
            if r["method"] == "baseline" and r["suite"] != "probe"
        ]
    )
    assert tally(baseline.values(), "paid") == 2369
    assert all(
        r["paid"] == r["requests"]
        and not any(
            int(r[k])
            for k in ("stale_values", "after_revocation", "audit_check_failed")
        )
        for r in rows
    )
    summary = []
    paired = []
    for m in PROFILES:
        s = [x for x in rows if x["mode"] == m and x["suite"] != "probe"]
        d = index([x for x in s if x["part"] in MAIN])
        assert d.keys() == comparison.keys() == baseline.keys()
        diffs = []
        for k, x in d.items():
            delta = int(x["paid"]) - int(baseline[k]["paid"])
            diffs.append(delta)
            paired.append(
                dict(
                    mode=m,
                    suite=k[0],
                    case=k[1],
                    historical=baseline[k]["paid"],
                    physical=x["paid"],
                    delta=delta,
                    passed=x["passed"],
                )
            )
        tests = [x for x in play if x["mode"] == m]
        assert len(tests) == 12 and [(x["paid"], x["raw_pass"]) for x in tests] == [
            (x["paid"], x["passed"]) for x in s if x["part"] == "win"
        ]

        def grade(parts):
            rs = [x for x in s if x["part"] in parts]
            return f'{tally(rs,"passed")}/{len(rs)}'

        originals = [x for x in s if x["suite"] == "lab-stress"]
        events = [x for x in s if x["part"] == "shock"]
        assert tally(events, "delivered_events") == 10 and not tally(
            events, "unapplied"
        )
        result = dict(
            mode=m,
            original=grade(MAIN),
            change=sum(diffs),
            fewer=sum(i < 0 for i in diffs),
            same=diffs.count(0),
            more=sum(i > 0 for i in diffs),
            stress30=tally(originals, "passed"),
            stress_requests=tally(originals, "paid"),
            old30=grade(("edges", "collections", "twins")),
            first4=tally(tests[:4], "raw_pass"),
            shock=grade(("shock",)),
            mixed=grade(("mixed",)),
            raw=grade(("win",)),
            live=tally(tests, "live_winner"),
            events_by_write=tally(tests, "event_by_write"),
        )
        result.update(
            {
                k: tally(d.values(), k)
                for k in "paid m1_hits m2_hits m3_hits prefetch published balances steps discovery delivered_events unapplied".split()
            }
        )
        result.update(
            {
                "changed_" + k: sum(d[i][k] != comparison[i][k] for i in d)
                for k in ("steps", "event_trace", "fail_trace", "answers", "attempts")
            }
        )
        assert not result["changed_answers"] and not result["changed_attempts"]
        print(m, result)
        summary.append(result)
    for m in (*PROFILES, "bound", "dual"):
        a, b = [x for x in latest if x["mode"] == m]
        assert a["condition"] == "steady" and b["condition"] == "changed"
        assert all(
            a[i] == b[i]
            for i in ("last_tool", "nth", "prefix", "chosen", "write_time", "paid")
        )
        assert (
            a["raw_pass"],
            a["live_winner"],
            b["raw_pass"],
            b["live_winner"],
            b["event_by_write"],
        ) == ("1", "1", "0", "0", "1")
        assert a["required"] != b["required"]
    stress = read(out / "stress.csv")
    assert len(stress) == 1100 and all(
        r["passed"] == "1"
        and not r["differences"]
        and r["base"] == r["paid"]
        and not any(int(r[k]) for k in ("stale", "revoked", "check_failed", "edits"))
        for r in stress
    )
    print("Stress", len(stress), tally(stress, "paid"))
    coverage = read(out / "coverage.csv")
    assert len(index(coverage)) == 90 and tally(coverage, "passed") == 90
    print(
        "Coverage",
        *(
            tally(coverage, f)
            for f in [
                "scanned",
                "uncovered",
                "separate_observations",
                "customer_link_missing",
                "needs_review",
            ]
        ),
    )
    causal = read(out / "causal.csv")
    wire = read(HERE.parent / "v20" / "wire.csv")
    totals = Counter()
    for x in wire:
        if x["mode"] == "live":
            totals[x["case"], x["tool"]] += int(x["paid"]) - int(x["failed"])
    thresholds = []
    for tool in sorted(set(x["tool"] for x in causal)):
        items = [x for x in causal if x["tool"] == tool]
        assert all(totals[x["case"], tool] == int(x["success"]) for x in items)

        def cap(r):
            return min(int(r["success"]), int(r["trigger"]))

        thresholds.append(
            dict(
                tool=tool,
                segments=len(items),
                different=sum(bool(x["target"]) for x in items),
                overlay=tally(items, "strict_overlay"),
                requests=tally(items, "success"),
                trigger_sum=sum(map(cap, items)),
                strict_sum=sum(cap(x) * int(x["strict_overlay"]) for x in items),
                attempts=tally(items, "trials"),
            )
        )
    assert len(causal) == 214 and tally(thresholds, "requests") == 1452
    print(
        "Perturbations",
        tally(thresholds, "attempts"),
        tally(thresholds, "different"),
        tally(thresholds, "trigger_sum"),
    )
    for f, rs in [("summary", summary), ("paired", paired), ("thresholds", thresholds)]:
        if out == HERE:
            assert read(out / (f + ".csv")) == [
                {k: str(v) for k, v in row.items()} for row in rs
            ]
        else:
            save(out / (f + ".csv"), rs)


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    if out != HERE:
        export(out)
    audit(out)
