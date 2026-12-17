"""Experimental within-batch evaluation. Keep every agent request and original delivery audit."""

from collections import defaultdict
from contextlib import contextmanager
from decimal import Decimal
from fractions import Fraction
from math import isfinite
from unittest.mock import patch
from exp_core.access import Access
from plan26 import Work, scope, key, family, value, FARE, COLS, exact_table


class Inline(Work):
    def __init__(self, text, tools, mode, stats, roster):
        super().__init__(text, tools, "base", stats, roster)
        self.mode26 = mode

    def before(self, calls, a):
        if not a or not calls:
            return super().before(calls, a)
        a._table = None
        ns = {c["name"] for c in calls}
        if (
            not ns <= COLS.keys()
            or not ns <= self.tools
            or not 3 <= len(calls) <= 32
            or self.book.disabled
        ):
            return super().before(calls, a)
        keys = list(map(key, calls))
        if (
            None in keys
            or len(set(keys)) != len(keys)
            or not exact_table(self.text, keys)
            or len(set(c["as"] for c in calls)) != len(calls)
        ):
            return super().before(calls, a)
        token = scope(a, calls[0]["name"], "travel")
        self.book.bind_model(token)
        if not token or not all(scope(a, n, "travel") == token for n in ns):
            return super().before(calls, a)
        a._table = Batch(self, keys, token)
        return super().before(calls, a)

    def after(self, calls, values):
        if self.access:
            table = getattr(self.access, "_table", None)
            if table and not table.remaining and not self.book.disabled:
                self.book.learn(table.actual)
            self.access._table = None
        return super().after(calls, values)


class Batch:
    def __init__(self, plan, keys, token):
        self.plan = plan
        self.remaining = list(keys)
        self.token = token
        self.actual = {}
        self.groups = defaultdict(list)
        self.last = {family(k): k for k in keys}

    def emit(self, a, n, args, fetch):
        k = key({"name": n, "arguments": args, "as": "slot"})
        if (
            not self.remaining
            or k != self.remaining.pop(0)
            or scope(a, n, "travel") != self.token
        ):
            a._table = None
            return fetch()
        f = family(k)
        witnesses = self.groups[f]
        edges = self.plan.book.edges
        if len(witnesses) >= 2 and k != self.last[f]:
            first, second = witnesses[:2]
            if (
                (k, first) in edges
                and (second, first) in edges
                and self.actual[first] * edges[second, first] == self.actual[second]
            ):
                z = self.actual[first] * edges[k, first]
                if isfinite(float(z)) and Fraction(Decimal(str(float(z)))) == z:
                    self.plan.stats["cover"] += 1
                    return (
                        {"travel_cost_list": [float(z)]}
                        if n == FARE
                        else {"exchanged_value": float(z)}
                    )
        v = fetch()
        p = value(n, v)
        if not p or scope(a, n, "travel") != self.token:
            a._table = None
            self.plan.book.disabled = True
            return v
        self.actual[k] = p
        witnesses.append(k)
        return v


@contextmanager
def physical():
    call = Access.call

    def dispatch(a, n, args, op):
        table = getattr(a, "_table", None)
        if table and n in COLS:
            return table.emit(a, n, args, lambda: call(a, n, args, op))
        return call(a, n, args, op)

    with patch.object(Access, "call", dispatch):
        yield
