"""External observer of actual HTTP sends. None of this data drives execution."""

from contextlib import contextmanager
from unittest.mock import patch
from collections import Counter
import json
from requests.adapters import HTTPAdapter
from exp_core.runner import MCP
from trial16 import write
import run27


@contextmanager
def witness(out, variant, part):
    measure = run27.run26.runner22.check.comp.measure
    rpc, tool, send = MCP.rpc, MCP.tool, HTTPAdapter.send
    rows = []
    records = []
    paid = False
    post = []
    groups = {}
    logical = step = turn = barrier = 0
    stack = []

    def wire(m, method, params=None, control=False):
        nonlocal paid, step, logical, turn
        saved = paid
        paid = not control
        if control and method == "tools/call":
            if params["name"] == "lab_note":
                logical += 1
            if params["name"] == "lab_advance":
                step += 1
                turn = params["arguments"]["turn"]
        try:
            return rpc(m, method, params, control)
        finally:
            paid = saved

    def dispatch(adapter, req, *args, **kwargs):
        if req.method == "POST" and req.url.endswith("/mcp"):
            msg = json.loads(req.body)
            n = msg.get("params", {}).get("name", msg["method"])
            kind = (
                "charge"
                if paid
                else (
                    "audit"
                    if n == "invoke" and msg["params"]["arguments"].get("shadow")
                    else "other"
                )
            )
            post.append(kind)
        return send(adapter, req, *args, **kwargs)

    def invoke(m, name, args, control=False):
        nonlocal barrier
        result = tool(m, name, args, control)
        if not control:
            n = args["name"] if name == "invoke" else name
            spec = contract.get(n, {})
            kind = spec.get("kind", "catalog" if name == "lab_list_tools" else "other")
            # Arguments and credential equality are compared only inside one execution.
            # Never output serialized values, keys or hashes of them.
            identity = json.dumps([name, args], sort_keys=True)
            gid = groups.setdefault(identity, len(groups) + 1)
            fail = (
                result.get("error_code", "") if result.get("ok", True) == False else ""
            )
            records.append(
                dict(
                    ordinal=len(records) + 1,
                    tool=n,
                    kind=kind,
                    protected=int(bool(spec.get("principal"))),
                    turn=turn,
                    step=step,
                    logical=logical,
                    barrier=barrier,
                    group=gid,
                    failure=fail,
                    slot=stack[-1] if stack else 0,
                )
            )
            if kind != "read" or fail:
                barrier += 1
        return result

    contract = {}
    index = 0
    from exp_core.access import Access

    original = Access.call

    def local(a, n, args, op):
        nonlocal index
        index += 1
        stack.append(index)
        try:
            return original(a, n, args, op)
        finally:
            stack.pop()

    def one(arm, s, k, t, path):
        nonlocal logical, step, turn, barrier, index
        logical = step = turn = barrier = index = 0
        post.clear()
        records.clear()
        groups.clear()
        contract.clear()
        init = Access.__init__

        def bind(a, *args, **kw):
            init(a, *args, **kw)
            contract.update(a.lab_contract)

        with patch.object(Access, "__init__", bind):
            r = measure(arm, s, k, t, path)
        counts = Counter(post)
        assert r["requests"] == counts["charge"] == len(records), (
            k,
            r["requests"],
            counts,
            len(records),
        )
        for item in records:
            rows.append(dict(variant=variant, part=part, suite=s, case=k, **item))
        totals.append(
            dict(
                variant=variant,
                part=part,
                suite=s,
                case=k,
                paid=counts["charge"],
                audit=counts["audit"],
                other=counts["other"],
                http=len(post),
                logical=logical,
            )
        )
        groups.clear()
        return r

    totals = []
    with (
        patch.object(HTTPAdapter, "send", dispatch),
        patch.object(MCP, "rpc", wire),
        patch.object(MCP, "tool", invoke),
        patch.object(run27.run26.runner22.check.comp, "measure", one),
        patch.object(Access, "call", local),
    ):
        yield
    write(out / f"{variant}-{part}-wire.csv", rows)
    write(out / f"{variant}-{part}-http.csv", totals)
