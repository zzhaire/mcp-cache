"""Separate application-level counterexamples, not an alternate answer path."""

from exp_core.lab.domains.appworld import AppWorldDomain
from pathlib import Path
from trial16 import check, write
from copy import deepcopy
import sys


def run(out):
    rows = []
    for s, k, t in check.cases("transfer"):
        if t.get("domain") != "appworld":
            continue
        d = AppWorldDomain(deepcopy(t))
        for i, g in enumerate(t["gold"]):
            for step in g["steps"]:
                for c in step:
                    name = c["name"]
                    if name not in ("spotify__show_song", "supervisor__show_profile"):
                        continue
                    args = c["arguments"]
                    before = d.call(name, args)
                    if name == "supervisor__show_profile":
                        field = "first_name"
                        change = dict(
                            kind="set",
                            app="supervisor",
                            model="Supervisor",
                            where={"email": t["email"]},
                            field=field,
                            value="Nora" if before[field] != "Nora" else "Ada",
                        )
                    else:
                        field = "play_count"
                        change = dict(
                            kind="add",
                            app="spotify",
                            model="Song",
                            where={"id": args["song_id"]},
                            field=field,
                            value=7,
                        )
                    d.apply(change)
                    after = d.call(name, args)
                    d.apply(dict(change, kind="set", value=before[field]))
                    reset = d.call(name, args)
                    assert after[field] != before[field] and reset == before
                    rows.append(
                        dict(
                            case=k,
                            turn=i,
                            tool=name,
                            field=field,
                            changed=int(before != after),
                            restored=int(reset == before),
                        )
                    )
        d.close()
    write(out / "public.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
