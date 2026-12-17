"""v12 paired replay, with current-decision public disclosure consumption."""

from pathlib import Path
import sys, json, hashlib
from collections import Counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "v12"))
from replay import run, check, TurnScript, read, write, local
from consume import Ready, split, key
from ours.publication import REPLACEMENTS_PREFACE
from packing import meter
from exact import roundtrip


def experiment(part, variant, folder):
    out = folder / variant
    out.mkdir(exist_ok=True, parents=True)
    runner = check.comp.runner
    collect0 = runner.collect_replacements
    factory = check.agent
    measure = check.comp.measure
    run0 = runner.run_task
    allow = set(
        local.config("receipts")["scheduler"]["overrides"]["ttl"]["client_only"][
            "public_static"
        ]
    )
    table = {}
    stats = Counter()
    reads = set()
    access0 = local.Access.call

    def observed(host, name, args, op):
        if host.lab_contract.get(name, {}).get("kind") == "read":
            reads.add(name)
        return access0(host, name, args, op)

    view = Ready()

    def collect(runtime, *a, **kw):
        items, size, ids = collect0(runtime, *a, **kw)
        if variant == "bind":
            view.collect(runtime, items, ids)
        return items, size, ids

    def measured(arm, suite, k, t, p):
        stats.clear()
        reads.clear()
        view.records.clear()
        r = measure(arm, suite, k, t, p)
        table[k] = {
            a: stats[a]
            for a in "bound full mixed model_steps logical tokens packed_tokens tools_tokens packed_tools_tokens pack_groups frames changed_frames refs display_rows".split()
        }
        return r

    def task(*a, **kw):
        r = run0(*a, **kw)
        stats["model_steps"] = r["model_calls"]
        stats["logical"] = r["logical_tool_calls"]
        return r

    def agent(t):
        actor = factory(t)

        def decide(model, context, trace, **kw):
            msgs = json.loads(context.split("Conversation:\n", 1)[1])
            if variant == "exact":
                context = roundtrip(context, msgs, reads, stats)
                return actor(model, context, trace, **kw)
            meter(context, msgs, stats)
            if variant == "base" or t.get("parallel"):
                return actor(model, context, trace, **kw)
            block = next(
                (m["content"] for m in reversed(msgs) if m["role"] == "runtime"), ""
            )
            shown = []
            if REPLACEMENTS_PREFACE in block:
                shown = json.JSONDecoder().raw_decode(
                    block.split(REPLACEMENTS_PREFACE, 1)[1]
                )[0]
            ready = view.available(shown)
            nxt = TurnScript.next_calls

            def step(script):
                calls = nxt(script)
                while calls and ready:
                    hits, vals, left = split(calls, ready, script.contract, allow)
                    if not hits:
                        return calls
                    stats["bound"] += len(hits)
                    script.record(hits, vals)
                    if left:
                        stats["mixed"] += 1
                        return left
                    stats["full"] += 1
                    calls = nxt(script)
                return calls

            with patch.object(TurnScript, "next_calls", step):
                return actor(model, context, trace, **kw)

        return decide

    with (
        patch.object(local.Access, "call", observed),
        patch.object(check.comp, "measure", measured),
        patch.object(check, "agent", agent),
        patch.object(runner, "collect_replacements", collect),
        patch.object(runner, "run_task", task),
    ):
        run(part, "both", out)
    rows = read(out / f"{part}-both.csv")
    write(
        folder / f"{part}-{variant}.csv",
        [dict(r, arm13=variant, **table[r["case"]]) for r in rows],
    )


if __name__ == "__main__":
    experiment(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
