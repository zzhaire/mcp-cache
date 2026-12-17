"""Isolated research candidates. Do not install as scheduler policies."""

from plan import ITEM, LIST, Planner, targets
from copy import deepcopy
from collections import Counter
import re

PRICE = "shop_get_price"
STOCK = "shop_get_stock"
TOOLS = (ITEM, PRICE, STOCK)


class Direct(Planner):
    question = ""

    def bind(self, host):
        ok = super().bind(host)
        if ok:
            names = targets(self.question)
            if names and all(
                re.fullmatch(r"[a-z][a-z0-9-]{0,35}", name) for name in names
            ):
                # No category, price or stock is predicted. Normal v11 verifies every response.
                table = self.routes.setdefault(None, {})
                for name in names:
                    table.setdefault(name, "sku-" + name)
        return ok


class Witness:
    """Negative controls. Scope the hypothesis to a single decision step."""

    def __init__(self, mode):
        self.mode = mode
        self.stats = Counter()
        self.clear()

    def clear(self):
        self.bound = None
        self.step = None
        self.values = {}
        self.reset_frame()

    def reset_frame(self):
        self.confirmed = False
        self.match = set()
        self.used = set()

    def binding(self, h):
        return (
            h.scope,
            h.scope_for(ITEM),
            h.subject_of(ITEM),
            h.tokens.get("shop"),
            h.runtime.auth_epoch,
        )

    def wrap(self, original):
        def call(h, n, a, op):
            if n not in TOOLS:
                if h.lab_contract.get(n, {}).get("kind") in (
                    "write",
                    "login",
                    "logout",
                ):
                    self.clear()
                return original(h, n, a, op)
            h.runtime._lapse_authorizations()
            b = self.binding(h)
            if self.bound != b:
                self.clear()
                self.bound = b
            if self.step != h.runtime.step:
                self.reset_frame()
                self.step = h.runtime.step
            spec = h.lab_contract.get(n, {})
            if (
                not all(b[:4])
                or spec.get("principal") != "shop"
                or spec.get("kind") != "read"
                or h.scope_for(n) != b[1]
                or h.subject_of(n) != b[2]
                or set(a) != {"sku"}
                or h.runtime._authorized_until.get("shop", 0) <= h.runtime.clock()
            ):
                self.clear()
                return original(h, n, a, op)
            key = (n, a["sku"])
            prior = self.values.get(key)
            other = (PRICE if n == STOCK else STOCK, a["sku"])
            choose = (self.mode == "class" and n == ITEM and self.confirmed) or (
                self.mode == "pair" and n in (PRICE, STOCK) and other in self.match
            )
            if choose and prior is not None and key not in self.used:
                self.used.add(key)
                self.stats[n] += 1
                return deepcopy(prior)
            self.used.add(key)
            try:
                r = original(h, n, a, op)
            except Exception:
                self.clear()
                raise
            if (
                not isinstance(r, dict)
                or r.get("sku") != a["sku"]
                or "error" in r
                or b != self.binding(h)
            ):
                self.clear()
                return r
            if n == ITEM and prior is not None:
                if prior == r:
                    self.confirmed = True
                else:
                    self.values = {k: v for k, v in self.values.items() if k[0] != ITEM}
                    self.confirmed = False
            if prior == r:
                self.match.add(key)
            else:
                self.match.discard(key)
            self.values[key] = deepcopy(r)
            return r

        return call
