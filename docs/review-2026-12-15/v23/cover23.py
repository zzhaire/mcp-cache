"""Offline coverage: can another real response from this batch supply the requested fields?"""

from collections import Counter
from pathlib import Path
from string import Formatter
from unittest.mock import patch
import sys, re
from causal23 import replay
from trial16 import check, local, write
from exp_core.lab.judge import score_row


def fields(answer, key):
    if not key:
        return None
    names = set()
    for _, name, _, _ in Formatter().parse(answer):
        if name is None:
            continue
        if name == key:
            return None
        if name.startswith(key + "["):
            match = re.fullmatch(r"\[(\w+)\]", name[len(key) :])
            if not match:
                return None
            names.add(match[1])
    return names or None


def facts(x):
    if isinstance(x, dict) and "error" not in x:
        yield x
    if isinstance(x, list):
        for row in x:
            if isinstance(row, dict) and "error" not in row:
                yield row


def classify(c, v, d, r, keys):
    if not isinstance(v, dict) or "error" in v or not keys <= v.keys():
        return
    if any(x not in r or r[x] != v[x] or type(r[x]) != type(v[x]) for x in keys):
        return
    # Reject coincidentally equal values for different objects.
    for name in ("account", "sku", "currency", "song_id", "line_id"):
        if name in c["arguments"]:
            if r.get(name) != c["arguments"][name] or v.get(name) != r[name]:
                return
            if c["name"] == "get_data_usage" and d["name"] == "get_details_by_id":
                return "customer_link_missing"
            if c["name"] == d["name"] and c["arguments"] == d["arguments"]:
                return "separate_observations"
            return "needs_review"
    if c["name"] == d["name"] and c["arguments"] == d["arguments"]:
        return "separate_observations"


def run(part, out):
    rows = []
    take = local.TurnScript.record
    for s, k, t in check.cases(part):
        if s == "probe":
            continue
        counts = Counter()

        def record(script, calls, results):
            if len(calls) >= 2:
                for i, (c, v) in enumerate(zip(calls, results, strict=True)):
                    if script.contract.get(c["name"], {}).get("kind") != "read":
                        continue
                    keys = fields(script.turn.get("answer", ""), c.get("as"))
                    if not keys:
                        continue
                    counts["scanned"] += 1
                    options = set()
                    for j, (d, x) in enumerate(zip(calls, results)):
                        if i == j:
                            continue
                        for r in facts(x):
                            label = classify(c, v, d, r, keys)
                            if label:
                                options.add(label)
                    for l in options:
                        counts[l] += 1
                    if not options:
                        counts["uncovered"] += 1
            return take(script, calls, results)

        with patch.object(local.TurnScript, "record", record):
            w, r = replay(t)
            try:
                rows.append(
                    dict(
                        suite=s,
                        case=k,
                        passed=int(score_row(r)["passed"]),
                        **{
                            f: counts[f]
                            for f in (
                                "scanned",
                                "uncovered",
                                "separate_observations",
                                "customer_link_missing",
                                "needs_review",
                            )
                        },
                    )
                )
            finally:
                if hasattr(w, "close"):
                    w.close()
        write(out / f"cover-{part}.csv", rows)


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
