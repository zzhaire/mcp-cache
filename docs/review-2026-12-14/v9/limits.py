"""Paired counterexamples using only synthetic fixtures. No model calls."""

from meter import BAL, LIST, tasks, write, read, HERE
from exp_core.lab.world import LabWorld
from collections import Counter, defaultdict
from pathlib import Path
import sys


def steps(t):
    n = 0
    for turn, g in enumerate(t["gold"]):
        for batch in g["steps"]:
            n += 1
            for c in batch:
                yield turn, n, c["name"], c["arguments"]


def run(t, seq, pos, events, skip):
    w = LabWorld({**t, "events": events})
    target_turn = seq[pos][0]
    previous = None
    visible = []
    for i, (turn, step, tool, args) in enumerate(seq):
        if turn > target_turn:
            break
        if previous != step:
            timing = w.advance(step, turn)
            visible.append((timing["now"], timing["catalog_version"]))
            previous = step
        if i == pos and skip:
            continue
        result = w.invoke(tool, args)
        if i == pos:
            return visible, result
        assert result["ok"], (tool, result)
        meta = w.note(tool)
        visible.append((result, meta["catalog_version"]))
    # Only the experimenter calls this extra diagnostic after saving the trace.
    return visible, w.invoke(BAL, seq[pos][3])


def witnesses(out, all_tasks):
    rows = []
    for name, t in all_tasks.items():
        assert not t["events"] and not t["faults"]
        seq = list(steps(t))
        counts = Counter()
        known = set()
        for i, (turn, step, tool, args) in enumerate(seq):
            if tool == BAL:
                # The transaction, if requested, has already finished.
                assert not any(
                    k
                    in (
                        "auth_login",
                        "bank_transfer",
                        "auth_logout",
                        "shop_place_order",
                    )
                    for u, _, k, _ in seq[i:]
                    if u == turn
                )
                assert i > 0
                prior = seq[i - 1][2]
                when = {"after_call": {"tool": prior, "nth": counts[prior]}}
                key = args["account"]
                deposit = [dict(kind="deposit", account=key, amount=37, **when)]
                revoke = [dict(kind="expire_session", app="bank", **when)]
                baseline, b = run(t, seq, i, [], True)
                change, c = run(t, seq, i, deposit, True)
                assert baseline == change and b["ok"] and c["ok"]
                assert c["value"]["balance"] == b["value"]["balance"] + 37
                normal, v = run(t, seq, i, [], False)
                expired, r = run(t, seq, i, revoke, False)
                assert (
                    normal == expired
                    and v == b
                    and not r["ok"]
                    and r["error_code"] == "unauthorized"
                )
                rows.append(
                    dict(
                        task=name,
                        turn=turn,
                        position=i,
                        account=key,
                        previous=int(key in known),
                        identical_if_omitted=int(baseline == change),
                        quiet=b["value"]["balance"],
                        external=c["value"]["balance"],
                        same_before_revocation_check=int(normal == expired),
                        revoked=r["error_code"],
                    )
                )
                known.add(key)
            counts[tool] += 1
    assert len(rows) == 436
    write(out / "witnesses.csv", rows)
    return rows


def account(out, all_tasks, meters):
    paid = defaultdict(Counter)
    for r in meters:
        paid[r["task"]][r["tool"]] += int(r["requests"])
    assert set(paid) == set(all_tasks) and len(paid) == 20
    rows = []
    for name, t in all_tasks.items():
        tools = paid[name]
        p = Counter()
        scope = 0
        # Only a hypothetical one-time report, with all sections declared
        # together. No live refresh, no retroactive joining, no claim of safety.
        whole = set()
        per_speaker = set()
        for i, g in enumerate(t["gold"]):
            calls = [c for b in g["steps"] for c in b]
            if any(
                c["name"]
                in ("bank_transfer", "shop_place_order", "auth_login", "auth_logout")
                for c in calls
            ):
                scope += 1
            balances = [c["arguments"]["account"] for c in calls if c["name"] == BAL]
            if not balances:
                continue
            p["turns"] += 1
            p["reads"] += len(balances)
            p["in_turn_duplicates"] += len(balances) - len(set(balances))
            p["one_bulk_per_turn_saved"] += len(balances) - 1
            if any(c["name"] == LIST for c in calls):
                assert len(balances) == 5
                p["full_reports"] += 1
                k = (scope, tuple(sorted(balances)))
                speaker = t["agents"][i] if t.get("agents") else "single"
                p["same_speaker_scenario"] += 6 * int((speaker, k) in per_speaker)
                p["one_owner_scenario"] += 6 * int(k in whole)
                whole.add(k)
                per_speaker.add((speaker, k))
        assert tools[BAL] == p["reads"] and tools[LIST] == p["full_reports"]
        rows.append(
            dict(
                task=name,
                requests=sum(tools.values()),
                balance=tools[BAL],
                directory=tools[LIST],
                turns=p["turns"],
                in_turn_duplicates=p["in_turn_duplicates"],
                existing_bulk_if_supported=p["one_bulk_per_turn_saved"],
                same_speaker_report=p["same_speaker_scenario"],
                one_owner_report=p["one_owner_scenario"],
            )
        )
    write(out / "limits.csv", rows)
    totals = {k: sum(r[k] for r in rows) for k in rows[0] if k != "task"}
    assert (
        totals["requests"] == 1008
        and totals["balance"] == 436
        and totals["in_turn_duplicates"] == 0
    )
    print(totals)
    return rows


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    if out == HERE:
        meters = read(out / "meter.csv")
    else:
        meters = sorted(
            [r for i in range(4) for r in read(out / f"part-{i}.csv")],
            key=lambda r: (r["task"], r["tool"]),
        )
        write(out / "meter.csv", meters)
    t = tasks()
    account(out, t, meters)
    rows = witnesses(out, t)
    print(
        len(rows), "observations;", sum(r["previous"] for r in rows), "previously seen"
    )
