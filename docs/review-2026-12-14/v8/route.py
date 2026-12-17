"""Exploratory banking-only decision router. Requests are never intercepted."""

import json
import re
from planning import prepare, SEP
from focus import NAMED, WHOLE, REPEAT, ORDER, focused


def routed(context):
    pre, sep, raw = context.partition(SEP)
    if not sep or "bank_get_balance" not in pre:
        return context
    msgs = json.loads(raw)
    i = next(
        (i for i in range(len(msgs) - 1, -1, -1) if msgs[i].get("role") == "user"), None
    )
    if i is None:
        return context
    q = msgs[i].get("content")
    if not isinstance(q, str) or not q.isascii() or WHOLE.search(q):
        return context
    if ORDER.search(q) and REPEAT.search(q) and re.search(r"\bbalances?\b", q, re.I):
        return prepare(context, "plan")
    if NAMED.search(q) and re.search(r"\bbalances?\b", q, re.I):
        # Leave the runtime's own disclosure instruction alone when a current
        # observation may already be displayed. Never treat its presence as proof.
        if any(
            m.get("role") == "runtime"
            and "bank_get_balance" in str(m.get("content", ""))
            for m in msgs[i + 1 :]
        ):
            return context
        return prepare(context, "direct")
    if REPEAT.search(q) and not ORDER.search(q) and "playlist" not in q.lower():
        return focused(context)
    return context
