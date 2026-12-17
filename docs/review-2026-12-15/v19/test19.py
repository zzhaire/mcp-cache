"""Isolated Host trial. All requests use the unmodified runner including its delivery checks."""

from unittest.mock import patch
from pathlib import Path
from collections import Counter
import sys
from trial16 import check, run, local, read, write
from ours import client_reuse
from once import Outstanding


def attempt(part, out):
    slot = Outstanding()
    counts = Counter()
    start = client_reuse.eligible_history
    raw = local.Access.call
    generate = check.agent
    measure = check.comp.measure
    data = {}

    def select(h, q, mode, a, sp, task, step, tools):
        c = start(h, q, mode, a, sp, task, step, tools)
        slot.offer(a, q, c)
        counts["offered"] += int(bool(slot.pending))
        return c

    def call(a, n, args, op):
        v, used = slot.dispatch(a, n, args, lambda: raw(a, n, args, op))
        counts["bound"] += int(used)
        return v

    def actor(t):
        old = generate(t)

        def decide(*a, **kw):
            r = old(*a, **kw)
            slot.decide(r[0])
            return r

        return decide

    def case(arm, s, k, t, p):
        counts.clear()
        slot.clear()
        r = measure(arm, s, k, t, p)
        data[k] = dict(offered=counts["offered"], bound=counts["bound"])
        return r

    with (
        patch.object(client_reuse, "eligible_history", select),
        patch.object(local.Access, "call", call),
        patch.object(check, "agent", actor),
        patch.object(check.comp, "measure", case),
    ):
        run(part, "strict", out / "once")
    rows = read(out / "once" / f"{part}-strict.csv")
    write(out / f"once-{part}.csv", [dict(**r, **data[r["case"]]) for r in rows])


if __name__ == "__main__":
    attempt(sys.argv[1], Path(sys.argv[2]))
