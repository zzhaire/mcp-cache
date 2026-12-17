"""Falsify reuse on migration tasks, in independent post-run worlds. Never save payloads."""

import json, sys
from pathlib import Path
from unittest.mock import patch
import final19
from certify import observed
from trial16 import check, write
from exp_core.lab.domains import make_world


def analyze(t, trace, k, s):
    w = make_world(t)
    contract = w.contract()
    seq = []
    seen = set()
    tests = []
    trigger = None
    try:
        for i, (n, a, v) in enumerate(trace):
            r = observed(w, n, a)
            seq.append(r)
            if n == "lab_note":
                trigger = dict(
                    after_call=dict(tool=a["name"], nth=w.logical[a["name"]])
                )
            elif n == "lab_advance":
                trigger = dict(at_time=w.now)
            elif n == "invoke":
                tool = a["name"]
                c = contract[tool]
                if c["kind"] != "read" or not v.get("ok"):
                    continue
                sig = (tool, json.dumps(a["arguments"], sort_keys=True))
                row = dict(
                    suite=s,
                    case=k,
                    tool=tool,
                    ordinal=i,
                    repeat=int(sig in seen),
                    matches=int(r.get("ok") and v["value"] == r["value"]),
                    field=0,
                    revocation=0,
                )
                seen.add(sig)
                tests.append((row, trigger, c))
    finally:
        w.close()
    for row, when, c in tests:
        i = row["ordinal"]
        if not row["matches"]:
            continue
        if c["principal"]:
            change = dict(kind="expire_session", app=c["principal"])
        elif row["tool"] == "spotify__show_song":
            change = dict(
                kind="add",
                app="spotify",
                model="Song",
                where=dict(id=trace[i][1]["arguments"]["song_id"]),
                field="play_count",
                value=77,
            )
        else:
            continue
        alt = make_world(dict(t, events=[*t.get("events", []), dict(**change, **when)]))
        try:
            for j in range(i):
                n, a, _ = trace[j]
                if observed(alt, n, a) != seq[j]:
                    break
            else:
                n, a, _ = trace[i]
                other = observed(alt, n, a)
                row["revocation"] = int(other.get("error_code") == "unauthorized")
                row["field"] = int(
                    other.get("ok") and other["value"] != seq[i]["value"]
                )
        finally:
            alt.close()
    return [r for r, _, _ in tests]


def run(out):
    method = check.comp.runner.MCP
    raw = method.tool
    measure = check.comp.measure
    trace = []
    rows = []

    def wire(self, n, a, control=False):
        v = raw(self, n, a, control)
        if n in ("lab_note", "lab_advance", "lab_list_tools") or (
            not control and n == "invoke"
        ):
            trace.append((n, json.loads(json.dumps(a)), v if n == "invoke" else None))
        return v

    def test(arm, s, k, t, p):
        trace.clear()
        r = measure(arm, s, k, t, p)
        batch = analyze(t, trace, k, s)
        trace.clear()
        rows.extend(batch)
        print(k, len(batch), sum(x["matches"] for x in batch), flush=True)
        write(out / "witness-transfer.csv", rows)
        return r

    with patch.object(method, "tool", wire), patch.object(check.comp, "measure", test):
        final19.main("transfer", out / "witness")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
