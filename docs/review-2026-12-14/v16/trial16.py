"""Local adapter around v15. Meter every non-control tool request."""

import sys
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from types import SimpleNamespace
from live import trial, check, local, read, write
import replay
from group import SearchBatch, ONE, MANY
from deadline import attach
from ours import client_reuse


def run(part, mode, out):
    folder = out / mode
    folder.mkdir(exist_ok=True, parents=True)
    mcp = check.comp.runner.MCP
    raw = mcp.tool
    init = local.Access.__init__
    hook = client_reuse.eligible_history
    measure = check.comp.measure
    data = {}
    counts = Counter()
    state = SimpleNamespace(rank=mode == "rank", stats=counts)

    def bind(self, *a, **kw):
        init(self, *a, **kw)
        if mode != "base":
            attach(self, counts)

    def setup(history, q, kind, access, speaker, task, step, tools):
        scope = (access.scope, task, access.scope_for(ONE), access.runtime.auth_epoch)
        if scope != state.scope:
            state.titles = {}
            state.scope = scope
        state.ready = (
            mode in ("rank", "window")
            and {ONE, MANY} <= {x["name"] for x in tools}
            and all(
                (s := access.lab_contract.get(n, {})).get("kind") == "read"
                and s.get("app") == "spotify"
                and s.get("principal", True) is None
                and s.get("reads") == ["spotify/state"]
                for n in (ONE, MANY)
            )
        )
        return hook(history, q, kind, access, speaker, task, step, tools)

    def wire(self, name, args, control=False):
        v = raw(self, name, args, control)
        if not control:
            n = args["name"] if name == "invoke" else name
            counts["paid"] += 1
            counts[n] += 1
            if name == "invoke":
                if v.get("ok"):
                    counts["ok_" + n] += 1
                if v.get("error_code") == "unauthorized":
                    counts["denied"] += 1
        return v

    def measured(a, s, k, t, p):
        counts.clear()
        state.scope = None
        state.ready = state.off = False
        state.titles = {}
        r = measure(a, s, k, t, p)
        assert counts["paid"] == r["requests"]
        data[k] = {
            n: counts[n]
            for n in (
                "paid",
                "expired",
                "expired_bank_get_balance",
                "auth_login",
                "denied",
                "ok_bank_get_balance",
                "windows",
                "rank",
                "miss",
            )
        }
        return r

    with (
        patch.object(local.Access, "__init__", bind),
        patch.object(client_reuse, "eligible_history", setup),
        patch.object(check.comp, "measure", measured),
        patch.object(mcp, "tool", wire),
        patch.object(replay, "Batch", lambda m: SearchBatch(m, state)),
    ):
        trial(part, "owned", folder)
    rows = read(folder / f"{part}-owned.csv")
    write(
        out / f"{part}-{mode}.csv",
        [dict(part=part, arm16=mode, **r, **data[r["case"]]) for r in rows],
    )


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
