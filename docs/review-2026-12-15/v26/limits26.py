"""Counterfactual isolation only. The decision code never sees these tasks or observations."""

from causal23 import replay, deepcopy, flatten, Counter, check, write, LabWorld
from unittest.mock import patch
from pathlib import Path
import sys
from pulse26 import FIELDS

NAMES = set(FIELDS) | {"bank_list_accounts", "shop_list_items"}


def observe(t):
    original = LabWorld.invoke
    seen = []

    def call(w, name, arguments, key=None, shadow=False, credentials=None):
        v = original(w, name, arguments, key, shadow, credentials)
        if not shadow:
            seen.append((name, v.get("error_code", ""), w.turn, w.step))
        return v

    with patch.object(LabWorld, "invoke", call):
        w, r = replay(t)
    return seen, r


def run(out):
    rows = []
    for s, k, t in check.cases("extra"):
        if s != "lab-team-dev":
            continue
        before, b = observe(deepcopy(t))
        ops = flatten(b)
        assert (
            not t.get("events") and len(before) == b["requests"] - b["catalog_requests"]
        )
        count = Counter()

        for j, (i, c) in enumerate(ops):
            name = c["name"]
            count[name] += 1
            if name not in NAMES:
                continue
            active = [l for l, z in enumerate(before) if z[0] == name][count[name] - 1]
            x = deepcopy(t)
            e = dict(kind="expire_session", app=name.split("_")[0])
            if j == 0 or ops[j - 1][0] != i:
                e["at_turn"] = i
            else:
                prev = ops[j - 1][1]["name"]
                e["after_call"] = dict(tool=prev, nth=count[prev] - (prev == name))
            x["events"] = [e]
            calls, r = observe(x)

            def history(rr):
                return [
                    (
                        ii,
                        y["name"],
                        y["arguments"],
                        y["error"],
                        y["text"] if y["name"] != "auth_login" else "",
                    )
                    for ii, y in flatten(rr)[:j]
                ]

            prefix = before[:active] == calls[:active] and history(b) == history(r)
            same_position = (
                before[active][0] == calls[active][0]
                and before[active][2:] == calls[active][2:]
            )
            refused = before[active][1] == "" and calls[active][1] == "unauthorized"
            rows.append(
                dict(
                    case=k,
                    tool=name,
                    index=j,
                    turn=i,
                    trigger="at_turn" if "at_turn" in e else "after_call",
                    prefix=int(prefix),
                    same_position=int(same_position),
                    refused=int(refused),
                    same_answers=int(b["answers"] == r["answers"]),
                    same_writes=int(b["writes"] == r["writes"]),
                    before=b["requests"],
                    after=r["requests"],
                )
            )
    write(out / "limits.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
