"""Additional full MCP checks. Synthetic user goals with alternative event placements."""

from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
import sys, subprocess
from trial16 import check
from trial21 import adapt
from exp_core.lab.domains.appworld import AppWorldDomain
from bulk import LIB, ONE, ALBUM
import final19

original = check.cases


def make(label):
    kind, when = label.split("-")
    source = next(t for s, k, t in original("transfer") if "gain_pipeline" in k)
    t = {
        k: deepcopy(source[k]) for k in ("domain", "source", "apps", "initial", "email")
    }
    prefix = source["gold"][0]["steps"][:3]
    title = "Echo Chamber Chronicles"
    example = AppWorldDomain(source)
    start = example.call(ONE, dict(song_id=2))["play_count"]
    effect = dict(
        kind="add",
        app="spotify",
        model="Song",
        where={"id": 2},
        field="play_count",
        value=77,
    )
    if kind == "album":
        ask = f'Tell me: the play count of each song in the album "{title}" in my Spotify library.'
        songs = [
            dict(name=ONE, arguments=dict(song_id=i), **{"as": f"s{i}"})
            for i in range(1, 8)
        ]
        goals = [ask]
        scripts = [
            dict(
                steps=prefix + [[dict(name=ALBUM, arguments={})], songs],
                answer="; ".join(
                    "song " + str(i) + " plays {s" + str(i) + "[play_count]}"
                    for i in range(1, 8)
                ),
            )
        ]
        action, nth = ONE, 1
    elif kind == "auth":
        q = "Tell me: the volume of my Spotify player, how many times song 2 has been played, the email of my spotify account."
        goals = ["Sign in to Spotify. Tell me the volume of my Spotify player.", q]
        vol = dict(name="spotify__show_volume", arguments={}, **{"as": "volume"})
        song = dict(name=ONE, arguments=dict(song_id=2), **{"as": "song"})
        user = dict(name="spotify__show_account", arguments={}, **{"as": "user"})
        scripts = [
            dict(steps=prefix + [[vol]], answer="volume {volume[volume]}"),
            dict(
                steps=prefix + [[vol, song, user]],
                answer="volume {volume[volume]}; song 2 plays {song[play_count]}; account {user[email]}",
            ),
        ]
        action, nth = "supervisor__show_account_passwords", 2
    elif kind == "pages":
        # Retain the playback write and additionally check the selected song’s observed play count.
        goals = [source["turns"][0]]
        scripts = [deepcopy(source["gold"][0])]
        target = next(
            c["arguments"]["song_id"]
            for step in scripts[0]["steps"]
            for c in step
            if c["name"] == "spotify__play_music"
        )
        effect.update(where={"id": target}, value=77)
        start = example.call(ONE, dict(song_id=target))["play_count"]
        for st in scripts[0]["steps"]:
            for c in st:
                if c["name"] == ONE and c["arguments"]["song_id"] == target:
                    c["as"] = "selected"

        scripts[0]["answer"] = "plays {selected[play_count]}"
        action, nth = LIB, 5
    if when == "early":
        effect.update(at_turn=0)
    if when == "late":
        effect.update(after_call=dict(tool=action, nth=nth))
    if when == "tail":
        if kind == "album":
            effect.update(where={"id": 7}, after_call=dict(tool=ONE, nth=6))
            start = example.call(ONE, dict(song_id=7))["play_count"]
        elif kind == "pages":
            effect.update(after_call=dict(tool=LIB, nth=9))
        else:
            effect.update(after_call=dict(tool="supervisor__show_profile", nth=2))

    t.update(
        id="twins-" + label,
        family="diagnostic",
        turns=goals,
        gold=scripts,
        events=[effect],
        faults=[],
        expected=dict(
            answers=[
                dict(
                    turn=len(goals) - 1,
                    contains=[start + 77],
                    labels={str(start + 77): "plays"},
                )
            ],
            write_log=(
                []
                if kind != "pages"
                else [
                    dict(tool=c["name"], arguments=c["arguments"])
                    for st in scripts[0]["steps"]
                    for c in st
                    if c["name"] in ("spotify__play_music", "supervisor__complete_task")
                ]
            ),
        ),
    )
    return t


def run(mode, out):
    launch = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for kind in ("album", "auth", "pages"):
            for when in ("early", "late", "tail"):
                selected = kind + "-" + when
                t = make(selected)
                yield "spot", t["id"], t

    def start(cmd, *args, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [cmd[0], str(Path(__file__).resolve()), "--serve", selected, *cmd[3:]]
        return launch(cmd, *args, **kw)

    with (
        patch.object(check, "cases", cases),
        patch.object(subprocess, "Popen", start),
        adapt(mode, out / f"{mode}-twins.csv"),
    ):
        final19.main("twins", out / mode)


if __name__ == "__main__":
    if sys.argv[1] == "--serve":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    else:
        run(sys.argv[1], Path(sys.argv[2]))
