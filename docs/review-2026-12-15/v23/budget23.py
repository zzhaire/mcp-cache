"""Conditional cost envelope, never an executable policy or global lower bound."""

from check23 import HERE, read, save, tally
import sys
from pathlib import Path
from collections import Counter


def export(root):
    data = read(root / "thresholds.csv")
    scoped = {x["tool"] for x in data}
    app = {
        "spotify__show_playlist_library",
        "spotify__show_song",
        "spotify__show_album_library",
        "supervisor__show_profile",
        "supervisor__show_account_passwords",
    }
    costs = Counter()
    wins = []
    for x in read(HERE.parent / "v20" / "wire.csv"):
        if x["mode"] != "guard":
            continue
        tool = x["tool"]
        n = int(x["paid"]) - int(x["failed"])
        costs["other"] += int(x["failed"])
        if tool in scoped:
            costs["lab"] += n
        elif tool in app:
            costs["app"] += n
        else:
            costs["other"] += n
        if tool == "spotify__play_music":
            wins.extend([x["case"]] * n)
    assert (
        costs == {"lab": 1452, "app": 175, "other": 830}
        and len(set(wins)) == len(wins) == 3
    )
    out = []
    for label, field in [
        ("matching_trigger_counts", "trigger_sum"),
        ("strict_overlay_only", "strict_sum"),
    ]:
        remain = sum(
            int(r["requests"] if r["tool"] == "bank_get_balance" else r[field])
            for r in data
        )
        for name, required in [
            ("same_playback_obligations", len(wins) * (9 + 10 + 6 + 1)),
            ("free_app_reads", 0),
        ]:
            total = costs["other"] + remain + required
            out.append(
                dict(
                    lab_condition=label,
                    transfer_condition=name,
                    unchanged=costs["other"],
                    lab=remain,
                    app=required,
                    total=total,
                    delta_vs_2369=total - 2369,
                    extra_needed_to_beat_2239=max(0, total - 2238),
                )
            )
    if root == HERE:
        assert read(root / "budget.csv") == [
            {k: str(v) for k, v in line.items()} for line in out
        ]
    else:
        save(root / "budget.csv", out)
    print("Conditional accounting verified")


if __name__ == "__main__":
    export(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
