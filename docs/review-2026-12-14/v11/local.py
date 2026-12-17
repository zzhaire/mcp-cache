"""MCP replay through the original scripted reader and scorer. Never calls a model."""

from pathlib import Path
import json, sys
from unittest.mock import patch
from collections import Counter
from plan import Planner, LIST, ITEM, PUBLIC, BAL, ARMS

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v9"))
from meter import read, write, check, config
from exp_core.access import Access
from exp_core.lab.harness import TurnScript


def policy(a):
    p = config("receipts")
    if a == "unpin":
        p["scheduler"]["overrides"]["ttl"]["client_only"]["public_static"] = []
    return p


def run(part, arm, out):
    base = check.comp.measure
    mcp = check.comp.runner.MCP

    def measure(a, suite, k, t, p):
        planner = Planner(a)
        paid = Counter()
        orig = mcp.tool

        def count(self, name, arguments, control=False):
            if not control:
                paid[arguments["name"] if name == "invoke" else name] += 1
            return orig(self, name, arguments, control)

        def factory(task):
            actor = check.agent(task)
            if task.get("parallel"):
                return actor
            turn = 0

            def decide(model, context, trace, **kw):
                nonlocal turn
                msgs = json.loads(context.split("Conversation:\n", 1)[1])
                q = next(m["content"] for m in reversed(msgs) if m["role"] == "user")
                speaker = task["agents"][turn] if task.get("agents") else None
                planner.start(turn, speaker, q)
                res, usage = actor(model, context, trace, **kw)
                if res["done"]:
                    if planner.pending:
                        planner.stats["unchecked"] += len(planner.pending)
                    turn += 1
                return res, usage

            return decide

        nxt = TurnScript.next_calls

        def step(script):
            calls = nxt(script)
            if t.get("parallel"):
                return calls
            return planner.filter(calls)

        with (
            patch.object(check.comp, "scripted_agent", factory),
            patch.object(TurnScript, "next_calls", step),
            patch.object(Access, "call", planner.intercept(Access.call)),
            patch.object(mcp, "tool", check.guarded_call(count)),
        ):
            r = base("receipts", suite, k, t, p)
        assert sum(paid.values()) == r["requests"]
        return dict(
            **r,
            variant=a,
            balance_rpc=paid[BAL],
            shop_list=paid[LIST],
            shop_detail=paid[ITEM],
            public_rpc=sum(paid[n] for n in PUBLIC),
            **{
                f: planner.stats[f]
                for f in (
                    "avoided",
                    "planned",
                    "verified",
                    "unchecked",
                    "mismatch",
                    "unsafe_hits",
                )
            },
        )

    with (
        patch.object(check, "client_policy", policy),
        patch.object(check.comp, "measure", measure),
    ):
        check.run(part, arm, out)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
