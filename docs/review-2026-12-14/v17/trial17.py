"""Replay v16 strict through the official runner with real local MCP traffic."""

from unittest.mock import patch
from collections import Counter
from pathlib import Path
import sys
from trial16 import run as prev, check, local, read, write, client_reuse
from shop import Direct, Witness, ITEM, PRICE, STOCK, LIST


def run(part, mode, out, joined=None):
    folder = out / mode
    folder.mkdir(parents=True, exist_ok=True)
    mcp = check.comp.runner.MCP
    send = mcp.tool
    orig = local.Access.call
    measure = check.comp.measure
    hook = client_reuse.eligible_history
    table = {}
    paid = Counter()
    probe = Witness(mode)

    def setup(history, q, *args):
        Direct.question = q
        return hook(history, q, *args)

    def wire(self, n, args, control=False):
        r = send(self, n, args, control)
        if not control:
            name = args["name"] if n == "invoke" else n
            paid[name] += 1
        return r

    def wrapped(a, s, k, t, p):
        paid.clear()
        if joined is not None:
            joined.clear()
        probe.clear()
        probe.stats.clear()
        Direct.question = ""
        r = measure(a, s, k, t, p)
        assert sum(paid.values()) == r["requests"]
        table[k] = dict(
            item=paid[ITEM],
            price=paid[PRICE],
            stock=paid[STOCK],
            list_rpc=paid[LIST],
            reused=sum((probe.stats if joined is None else joined).values()),
        )
        return r

    with (
        patch.object(mcp, "tool", wire),
        patch.object(check.comp, "measure", wrapped),
        patch.object(local, "Planner", Direct if mode == "direct" else local.Planner),
        patch.object(
            local.Access,
            "call",
            probe.wrap(orig) if mode in ("pair", "class") else orig,
        ),
        patch.object(client_reuse, "eligible_history", setup),
    ):
        prev(part, "strict", folder)
    rows = read(folder / f"{part}-strict.csv")
    write(
        out / f"{part}-{mode}.csv",
        [dict(arm17=mode, **r, **table[r["case"]]) for r in rows],
    )


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
