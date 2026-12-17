"""Paired replay of full multi-turn read-only transcripts. Select on question grammar only."""

from pathlib import Path
import json, re, sys
from unittest.mock import patch
from trial16 import check, run, local, read, write

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "review-2026-12-14" / "v18")
)
from intent import compile_read, render, steps, BAL
from copy import deepcopy

FOLDERS = ["receipts-nOd3PL", "client-only-3kF499"]
PUBLIC = "ref_get_rate"


def follow(q, last):
    if not last or last["serial"]:
        return
    if q in ("Give me all of that once more.", "Tell me the same four things again."):
        if q.startswith("Tell") and len(last["reads"]) != 4:
            return
        return dict(login=[], serial=False, reads=deepcopy(last["reads"]))
    m = re.fullmatch(
        r"Tell me the ([a-z][a-z0-9_-]{0,39}) balance and check my orders again\. Sign in again if needed\.",
        q,
    )
    if m and [r["name"] for r in last["reads"]] == [BAL, "shop_list_orders"]:
        p = dict(login=[], serial=False, reads=deepcopy(last["reads"]))
        p["reads"][0].update(label=m[1], arguments=dict(account=m[1]))
        return p


def traces():
    for s, k, t in check.cases("checks"):
        if s == "probe" or len(t["turns"]) < 2:
            continue
        plan = compile_read(t["turns"][0])
        if not plan:
            continue
        for q in t["turns"][1:]:
            plan = follow(q, plan)
            if not plan:
                break
        if plan:
            for d in FOLDERS:
                for f in sorted(Path("results", d).glob("**/" + k + "/*/*.jsonl")):
                    yield s, k, t, f


def recorded(t, f):
    events = list(map(json.loads, f.open()))
    start = next(
        e
        for e in events
        if e.get("kind") == "mcp"
        and e["request"].get("params", {}).get("name") == "benchmark_init"
    )
    assert (
        json.loads(start["response"]["result"]["content"][0]["text"])["turns"]
        == t["turns"]
    )
    p = compile_read(t["turns"][0])
    batches = [[] for q in t["turns"]]
    for e in events:
        if e["kind"] != "action":
            continue
        n, args = e["name"], e["arguments"]
        if n == "auth_login":
            args = next(
                c["arguments"]
                for c in p["login"]
                if c["arguments"]["username"] == args["username"]
                and c["arguments"]["app"] == args["app"]
            )
        else:
            assert n in {
                BAL,
                "bank_list_accounts",
                "shop_list_orders",
                "shop_get_item",
                PUBLIC,
            }
        turn = batches[e["turn"]]
        while len(turn) <= e["step"]:
            turn.append([])
        turn[e["step"]].append(dict(name=n, arguments=args))
    return batches


def trial(s, k, t, f, arm, out):
    batches = recorded(t, f)
    first = check.agent
    nxt = local.TurnScript.next_calls
    record = local.TurnScript.record
    last = None
    stats = dict(complete=0, cut=0, repaired=0)
    stable = {}

    def factory(task):
        script = [
            dict(steps=b, answer="", q=q, no_recover=True)
            for q, b in zip(t["turns"], batches, strict=True)
        ]
        return first(dict(task, gold=script))

    def advance(obj):
        if not hasattr(obj, "missing"):
            obj.p = follow(obj.turn["q"], last) if last else compile_read(obj.turn["q"])
            obj.missing = list(obj.p["reads"])
            obj.seen = {}
            for r in obj.missing.copy():
                if r["name"] == PUBLIC and r["arguments"]["currency"] in stable:
                    obj.missing.remove(r)
                    obj.seen[r["as"]] = stable[r["arguments"]["currency"]]
        if (
            arm != "recorded"
            and not obj.missing
            and render(obj.p, obj.seen)
            and obj.queue
        ):
            stats["cut"] += sum(len(c) for c, _ in obj.queue)
            obj.queue.clear()
        calls = nxt(obj)
        if (
            calls is None
            and obj.missing
            and arm == "fill"
            and not hasattr(obj, "tried")
        ):
            obj.tried = True
            obj._recovering = False
            stats["repaired"] += len(obj.missing)
            return [dict(name=r["name"], arguments=r["arguments"]) for r in obj.missing]
        return calls

    def save(obj, calls, values):
        record(obj, calls, values)
        for c, v in zip(calls, values, strict=True):
            if isinstance(v, dict) and "error" in v:
                continue
            if c["name"] == PUBLIC:
                stable[c["arguments"]["currency"]] = v
            for r in obj.p["reads"]:
                if (r["name"], r["arguments"]) == (c["name"], c["arguments"]):
                    obj.seen[r["as"]] = v
                    if r in obj.missing:
                        obj.missing.remove(r)
                    break

    def finish(obj):
        nonlocal last
        last = obj.p
        text = render(obj.p, obj.seen)
        stats["complete"] += int(bool(text))
        return text or "Insufficient live evidence."

    name = f.stem
    dest = out / "stop" / name / arm
    with (
        patch.object(check, "cases", lambda part: iter([(s, k, t)])),
        patch.object(check, "agent", factory),
        patch.object(local.TurnScript, "next_calls", advance),
        patch.object(local.TurnScript, "record", save),
        patch.object(local.TurnScript, "answer", finish),
    ):
        run("checks", "strict", dest)
    r = read(dest / "checks-strict.csv")[0]
    return dict(
        source="/".join(f.parts[1:-3] + (f.parent.name,)),
        case=k,
        method=arm,
        turns=len(t["turns"]),
        **stats,
        **{
            j: r[j]
            for j in "passed requests paid ok_bank_get_balance m2_hits published prefetch stale_values after_revocation audit_check_failed".split()
        },
    )


if __name__ == "__main__":
    out = Path(sys.argv[1])
    arm = sys.argv[2]
    write(
        out / f"stop-{arm}.csv",
        [trial(s, k, t, f, arm, out) for s, k, t, f in traces()],
    )
