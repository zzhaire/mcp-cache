"""Isolate the two earlier collection rewrites using ordinary AppWorld reads."""

from pathlib import Path
import subprocess, sys
from unittest.mock import patch
from trial16 import run, check
from bulk import ONE, LIB, ALBUM
from exp_core.lab.domains.appworld import AppWorldDomain
import final19

original = check.cases


def make(m):
    source = next(t for s, k, t in original("transfer") if "gain_pipeline" in k)
    t = {k: source[k] for k in ("domain", "source", "apps", "initial", "email")}
    late = m.endswith("-late")
    pages = m.startswith("pages")
    event = dict(
        kind="add",
        app="spotify",
        model="Song",
        where=dict(id=2),
        field="play_count",
        value=77,
    )
    if late:
        event["after_call"] = dict(tool=LIB if pages else ONE, nth=5 if pages else 1)
    else:
        event["at_turn"] = 0
    # Obtain the target outside both decision policies. Each trial starts its own instance.
    env = AppWorldDomain(source)
    env.apply(event)
    target = env.call(ONE, dict(song_id=2))["play_count"]
    prefix = source["gold"][0]["steps"][:3]
    if pages:
        prep = source["gold"][0]["steps"][3:5]
        reads = [dict(name=ONE, arguments=dict(song_id=2), **{"as": "s2"})]
        ask = "Look through the first ten pages of the playlist library. Then give the play count of song 2."
    else:
        prep = [[dict(name=ALBUM, arguments={})]]
        reads = [
            dict(name=ONE, arguments=dict(song_id=n), **{"as": f"s{n}"})
            for n in range(1, 8)
        ]
        ask = "Look up the album library and check songs 1 through 7 in order. Report the play count of song 2."
    t.update(
        family="diagnostic",
        id="bulk-" + m,
        turns=[ask],
        gold=[dict(steps=prefix + prep + [reads], answer="plays {s2[play_count]}")],
        events=[event],
        faults=[],
        expected=dict(
            answers=[dict(turn=0, contains=[target], labels={str(target): "plays"})],
            write_log=[],
        ),
    )
    return t


def test(arm, out):
    selected = None

    def cases(part):
        nonlocal selected
        for m in ("album-early", "album-late", "pages-early", "pages-late"):
            selected = m
            t = make(m)
            yield "spot", t["id"], t

    launch = subprocess.Popen

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                selected,
                *cmd[3:],
            ]
        return launch(cmd, *a, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        if arm == "baseline":
            run("collections", "strict", out / "baseline")
        else:
            final19.main("collections", out / "done")


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        test(sys.argv[1], Path(sys.argv[2]))
