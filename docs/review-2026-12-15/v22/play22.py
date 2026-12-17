"""Counterfactual action audit, independent of planner. Extra copies only after the run."""

from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
import sys, subprocess, hashlib, json
from runner22 import check, adapt, final19, write
from rankrisk import make, ONE, PLAY, LIB
from certify import observed
from exp_core.lab.domains import make_world
from bulk import MANY

OPTIONS = (
    "early",
    "page",
    "first",
    "last",
    "clock",
    "between",
    "at_write",
    "post_search",
    "later",
    "last_search",
)


def fixture(when):
    t = make(when if when in OPTIONS[:4] else "early")
    t["id"] = "live-" + when
    t["step_seconds"] = 10
    if when == "end_repeat":
        e = t["events"][0]
        e.pop("at_turn")
        e["after_call"] = dict(tool=MANY, nth=6)
    elif when == "end_point":
        e = t["events"][0]
        e.pop("at_turn")
        e["after_call"] = dict(
            tool=ONE,
            nth=sum(c["name"] == ONE for b in t["gold"][0]["steps"] for c in b),
        )
    elif when not in OPTIONS[:4]:
        e = t["events"][0]
        e.pop("at_turn")
        if when in ("last_search", "post_search"):
            e["after_call"] = dict(tool=MANY, nth=1 if when == "post_search" else 3)
        else:
            e["at_time"] = {"clock": 60, "between": 70, "at_write": 80, "later": 90}[
                when
            ]
    return t


def hindsight(t, trace):
    # All measurements are from a separate world after the graded process finishes.
    w = make_world(t)
    playlist = set()
    checked = 0
    found = None
    try:
        for n, a, v in trace:
            if n == "invoke" and a["name"] == PLAY:
                assert len(playlist) > 1
                counts = {
                    i: w.domain.call(ONE, dict(song_id=i))["play_count"]
                    for i in playlist
                }
                target = a["arguments"]["song_id"]
                best = max(counts.values())
                found = dict(
                    live_winner=int(counts.get(target) == best),
                    members=len(counts),
                    gap=best - counts[target],
                    event_by_write=len(w.applied_events),
                    write_time=w.now,
                )
            r = observed(w, n, a)
            if n == "invoke":
                assert v.get("ok") == r.get("ok")
                if a["name"] in (ONE, LIB, MANY):
                    assert r.get("value") == v.get("value"), (t["id"], a["name"])
                    checked += 1
                if a["name"] == LIB:
                    for row in r.get("value", []):
                        if "from my " + row["title"] + " playlist." in t["turns"][0]:
                            playlist.update(row["song_ids"])
        assert found
        return dict(**found, checked=checked, events=len(w.applied_events))
    finally:
        w.close()


def run(mode, out, edge=False):
    out.mkdir(exist_ok=True, parents=True)
    launch = subprocess.Popen
    rows = []
    selected = None
    trace = []
    signals = []
    complete = []
    pair = edge == "pair"

    def cases(part):
        nonlocal selected
        options = (
            (("end_point", "end_repeat") if mode == "dual" else ("end_point",))
            if edge
            else OPTIONS
        )
        if pair:
            options = (
                "later",
                dict(dual="end_repeat", retained="end_point", bound="last_search")[
                    mode
                ],
            )
        for selected in options:
            t = fixture(selected)
            yield "spot", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", selected, *cmd[3:]]
        return launch(cmd, *args, **kw)

    m = check.comp.runner.MCP
    raw = m.tool
    measure = check.comp.measure

    def wire(obj, n, a, control=False):
        v = raw(obj, n, a, control)
        if pair and not complete:
            if n == "invoke" and a["name"] == PLAY:
                complete.append(a["arguments"]["song_id"])
            elif n in ("lab_advance", "lab_note"):
                signals.append(
                    [n, {k: v[k] for k in ("now", "catalog_version") if k in v}]
                )
            elif n == "invoke":
                signals.append(
                    [
                        a["name"],
                        v.get("ok"),
                        v.get("value") if a["name"] in (ONE, LIB, MANY) else None,
                    ]
                )

        if (
            n in ("lab_advance", "lab_note", "lab_list_tools")
            or n == "invoke"
            and not control
        ):
            trace.append((n, deepcopy(a), v if n == "invoke" else None))
        return v

    def case(arm, s, k, t, p):
        trace.clear()
        signals.clear()
        complete.clear()
        result = measure(arm, s, k, t, p)
        stats = hindsight(t, trace)
        if pair:
            stats.update(
                chosen=complete[0],
                prefix=hashlib.sha256(
                    json.dumps(signals, sort_keys=True).encode()
                ).hexdigest(),
            )
        trace.clear()
        rows.append(
            dict(
                mode=mode,
                case=selected,
                raw_pass=result["passed"],
                paid=result["requests"],
                **stats,
            )
        )
        write(out / f"truth-{mode}.csv", rows)
        return result

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        patch.object(m, "tool", wire),
        patch.object(check.comp, "measure", case),
        adapt(mode, out / f"{mode}-win.csv"),
    ):
        final19.main("win", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = fixture(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        run(sys.argv[1], Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else False)
