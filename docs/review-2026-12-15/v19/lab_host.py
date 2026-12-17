"""Single-process adapter for a single isolated Lab run with client-receipts."""

from collections import Counter
from contextlib import contextmanager
from unittest.mock import patch
from exp_core import runner
from exp_core.access import Access
from ours import client_reuse
from deadline import attach
from once import Outstanding


@contextmanager
def host():
    # Bind to one sequential runner at a time, no changes to policy, scripts, or model prompts.
    old = runner.generate
    start = client_reuse.eligible_history
    raw = Access.call
    init = Access.__init__
    slot = Outstanding()
    stats = Counter()
    first_args = None

    def register(a, *args, **kw):
        init(a, *args, **kw)
        attach(a, stats)

    def select(h, q, mode, a, sp, task, step, tools):
        c = start(h, q, mode, a, sp, task, step, tools)
        slot.offer(a, q, c)
        stats["offered"] += int(bool(slot.pending))
        return c

    def call(a, n, args, op):
        nonlocal first_args
        if first_args is not None and first_args is not args:
            slot.clear()
        first_args = None
        v, used = slot.dispatch(a, n, args, lambda: raw(a, n, args, op))
        stats["bound"] += int(used)
        return v

    def generate(*args, **kwargs):
        nonlocal first_args
        result = old(*args, **kwargs)
        slot.decide(result[0])
        calls = result[0].get("calls") or []
        first_args = calls[0]["arguments"] if calls else None
        return result

    with (
        patch.object(client_reuse, "eligible_history", select),
        patch.object(Access, "__init__", register),
        patch.object(Access, "call", call),
        patch.object(runner, "generate", generate),
    ):
        try:
            yield stats
        finally:
            slot.clear()
