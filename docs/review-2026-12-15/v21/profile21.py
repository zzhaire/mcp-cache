"""Offline attribution only. Nothing from this analysis is available to the planner."""

from trial16 import check, local, write, read
from guard import logged_out
from unittest.mock import patch
from collections import Counter
import final19, sys, re
from pathlib import Path


def run(part, out):
    rows = []
    script = local.TurnScript
    take = script.next_calls
    m = check.comp.runner.MCP
    raw = m.tool
    measure = check.comp.measure
    costs = Counter()
    active = []

    def step(obj):
        batch = take(obj)
        active.clear()
        for c in batch or ():
            alias = c.get("as")
            tool = c["name"]
            kind = obj.contract.get(tool, {}).get("kind", "unknown")
            role = kind
            if kind == "read":
                if alias and re.search(
                    r"\{" + re.escape(alias) + r"(?=[\[\}:!])", obj.turn["answer"]
                ):
                    role = "answer"
                elif alias and any(
                    alias == k.get("if_error") or alias in str(k.get("if", ""))
                    for st in obj.turn["steps"]
                    for k in st
                ):
                    role = "conditional"
                else:
                    role = "other_read"
            active.append((tool, role))
        return batch

    old = local.Access.call
    at = None

    def call(a, n, args, op):
        nonlocal at
        assert at is None
        if active and n == active[0][0]:
            at = active.pop(0)
        try:
            return old(a, n, args, op)
        finally:
            at = None

    def wire(a, n, args, control=False):
        v = raw(a, n, args, control)
        if not control:
            tool = args["name"] if n == "invoke" else n
            if n != "invoke":
                role = "catalog"
            elif not v.get("ok"):
                role = "failure"
            elif at and at[0] == tool:
                role = at[1]
            elif tool == "auth_login":
                role = "login"
            else:
                role = "outside"
            costs[tool, role] += 1
        return v

    def case(a, s, k, t, p):
        active.clear()
        costs.clear()
        r = measure(a, s, k, t, p)
        assert sum(costs.values()) == r["requests"]
        if s != "probe":
            assert r["passed"]
            for (tool, role), n in sorted(costs.items()):
                rows.append(dict(suite=s, case=k, tool=tool, role=role, requests=n))
        return r

    with (
        logged_out(),
        patch.object(script, "next_calls", step),
        patch.object(m, "tool", wire),
        patch.object(local.Access, "call", call),
        patch.object(check.comp, "measure", case),
    ):
        final19.main(part, out / "role-audit")
    write(out / f"roles-{part}.csv", rows)


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]))
