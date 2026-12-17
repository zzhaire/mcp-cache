"""Generate a new, independent test from a completed run. No online event selection."""

from collections import Counter
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import sys, subprocess, json, hashlib
import runner22, play22
from runner22 import check, final19, write
from play22 import PLAY, ONE, MANY, LIB
from physical23 import Stage
from engine22 import Stage as Previous


def fixture(name, nth):
    t = play22.fixture("early")
    t["id"] = "atomic-selection"
    if not name:
        t["expected"]["write_log"][0]["arguments"] = deepcopy(
            next(
                c["arguments"]
                for batch in t["gold"][0]["steps"]
                for c in batch
                if c["name"] == PLAY
            )
        )
        t["events"] = []
    else:
        t["events"][0].pop("at_turn")
        t["events"][0]["after_call"] = dict(tool=name, nth=nth)
    return t


def run(mode, dest):
    dest.mkdir(exist_ok=True, parents=True)
    rows = []
    launch = subprocess.Popen
    trace = []
    signals = []
    schedule = ("", 0)
    raw = check.comp.runner.MCP.tool
    measure = check.comp.measure
    stopped = False

    def cases(part):
        nonlocal schedule
        for i in range(2):
            if i:
                schedule = (rows[0]["last_tool"], rows[0]["nth"])
            t = fixture(*schedule)
            yield "spot", "witness-" + str(i), t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--serve",
                schedule[0],
                str(schedule[1]),
                *cmd[3:],
            ]
        return launch(cmd, *args, **kw)

    def wire(obj, n, a, control=False):
        nonlocal stopped
        v = raw(obj, n, a, control)
        if (
            n in ("lab_advance", "lab_note", "lab_list_tools")
            or n == "invoke"
            and not control
        ):
            trace.append((n, deepcopy(a), v if n == "invoke" else None))
            if not stopped:
                if n == "invoke" and a["name"] == PLAY:
                    stopped = True
                elif n in ("lab_advance", "lab_note"):
                    signals.append(
                        [n, a.get("name"), v.get("now"), v.get("catalog_version")]
                    )
                elif n == "invoke":
                    song = a["name"] in (ONE, MANY, LIB)
                    signals.append(
                        [
                            a["name"],
                            a["arguments"] if song else None,
                            v.get("ok"),
                            v.get("value") if song else None,
                        ]
                    )
                else:
                    signals.append([n, v["version"]])
        return v

    def test(arm, s, k, t, p):
        nonlocal stopped
        stopped = False
        trace.clear()
        signals.clear()
        result = measure(arm, s, k, t, p)
        counts = Counter()
        for op, a, v in trace:
            if op == "invoke" and a["name"] == PLAY:
                chosen = a["arguments"]["song_id"]
                break
            if op == "lab_note":
                last = a["name"]
                counts[last] += 1
        assert last in {ONE, MANY}
        stats = play22.hindsight(t, trace)
        rows.append(
            dict(
                mode=mode,
                condition="changed" if schedule[0] else "steady",
                last_tool=last,
                nth=counts[last],
                chosen=chosen,
                required=t["expected"]["write_log"][0]["arguments"]["song_id"],
                raw_pass=result["passed"],
                paid=result["requests"],
                **stats,
                prefix=hashlib.sha256(
                    json.dumps(signals, sort_keys=True).encode()
                ).hexdigest(),
            )
        )
        write(dest / f"{mode}-pair.csv", rows)
        return result

    stage = Previous if mode in ("retained", "bound", "dual", "ordered") else Stage
    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        patch.object(check.comp.runner.MCP, "tool", wire),
        patch.object(check.comp, "measure", test),
        patch.object(runner22, "Stage", stage),
        runner22.adapt(mode, dest / f"{mode}-physical.csv"),
    ):
        final19.main("probe23", dest / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = fixture(sys.argv[2], int(sys.argv[3]))
        del sys.argv[1:4]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        run(sys.argv[1], Path(sys.argv[2]))
