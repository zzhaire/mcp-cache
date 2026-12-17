"""Adversarial checks for the credential preflight barrier; all updates are in local simulators."""

from unittest.mock import patch
from copy import deepcopy
from pathlib import Path
from runner22 import check
from route27 import Memory, Plan, SOURCE, SECRET
from trial16 import write
import pressure24, sys


def build(domain, kind, position):
    src = next(
        t
        for s, k, t in check.cases("transfer")
        if k.endswith("-combo") and ("60d0" if domain == "payment" else "c901732") in k
    )
    t = {k: deepcopy(src[k]) for k in ("domain", "source", "apps", "initial", "email")}
    if domain == "payment":
        e = dict(
            kind="add",
            app="venmo",
            model="User",
            where=dict(email=t["email"]),
            field="venmo_balance",
            value=25.0,
        )
        i = 1
    else:
        e = dict(
            kind="set",
            app="spotify",
            model="MusicPlayer",
            where={"user_id": {"of": ["User", {"email": t["email"]}, "id"]}},
            field="volume",
            value=3,
            **{"else": 7},
        )
        i = 3
    e["after_call"] = dict(tool=kind, nth=position)
    path = (i, 4 if domain == "payment" else i, i)
    t.update(
        id="after-" + domain + "-" + str(position),
        family="diagnostic",
        events=[e],
        faults=[],
        turns=[src["turns"][j] for j in path],
        gold=[deepcopy(src["gold"][j]) for j in path],
        expected=dict(answers=[], write_log=[]),
    )
    return t


def run(out):
    rows = []
    with (
        patch.object(pressure24, "Stage", Plan),
        patch.object(pressure24, "Roster", Memory),
    ):
        for domain in ("payment", "device"):
            for kind in (SOURCE, SECRET):
                for pos in (2, 3):
                    t = build(domain, kind, pos)
                    quiet = deepcopy(t)
                    quiet["events"] = []
                    ref, _ = pressure24.attempt(t, "plain")
                    old, _ = pressure24.attempt(quiet, "plain")
                    assert old["answers"][-1] != ref["answers"][-1]
                    for mode in ["shield", "intent", "payguard", "plain"]:
                        r, stats = (
                            pressure24.attempt(t, mode)
                            if mode != "plain"
                            else (ref, {"discovery": 0})
                        )
                        rows.append(
                            dict(
                                domain=domain,
                                tool=kind,
                                position=pos,
                                mode=mode,
                                requests=r["requests"],
                                reference=ref["requests"],
                                exact=int(ref["answers"] == r["answers"]),
                                writes=int(ref["writes"] == r["writes"]),
                                errors=int(r["errors"] == ref["errors"]),
                                state=int(r["final_state"] == ref["final_state"]),
                                skips=stats["discovery"],
                            )
                        )
    write(out / "after.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
