"""Experimental Host task compiler for category vectors. Never store category values between decisions."""

from itertools import combinations
import re
from collections import Counter

ITEM = "shop_get_item"
BAL = "bank_get_balance"
PRICE = "shop_get_price"
STOCK = "shop_get_stock"
LIST = "shop_list_items"
ACCOUNTS = "bank_list_accounts"
ORDERS = "shop_list_orders"


class Equality:
    """Non-transitive pair evidence, scoped to a single current shop session."""

    def __init__(self):
        self.scope = None
        self.same = Counter()

    def bind(self, a):
        if a is None:
            return False
        rt = a.runtime
        key = (
            id(a),
            a.scope,
            a.subject_of(ITEM),
            a.tokens.get("shop"),
            a.scope_for(ITEM),
            rt.auth_epoch,
        )
        if self.scope != key:
            self.same.clear()
            self.scope = key
        spec = a.lab_contract.get(ITEM, {})
        return (
            all(key[:5])
            and spec.get("principal") == "shop"
            and spec.get("kind") == "read"
            and spec.get("fresh_class") == "static"
            and rt._authorized_until.get("shop", 0) > rt.clock()
        )

    def observe(self, rows):
        for u, v in combinations(sorted(rows), 2):
            if rows[u] == rows[v]:
                self.same[u, v] += 1
            else:
                self.same.pop((u, v), None)


class Plan:
    def __init__(self, text, tools, mode, stats, roster):
        self.text = text
        self.tools = tools
        self.stats = stats
        self.mode = mode
        self.eq = roster
        self.plan = self
        self.access = None
        self.derivations = {}
        self.deferred = []
        self.directory = None
        self.scope = None
        self.blocked = False

    def before(self, calls, a):
        self.access = a
        if not calls or self.mode == "control" or ITEM not in self.tools:
            return calls
        if self.blocked or not self.eq.bind(a):
            return calls
        self.scope = self.eq.scope
        if not any(c["name"] == ITEM for c in calls):
            return calls
        if not re.search(r"\bcategor(?:ies|y)\b", self.text, re.I):
            return calls
        if (
            re.search(
                r"\b(?:individually|separately|sequentially|after each|before each|again|order|transfer|then|price|stock|inventory)\b",
                self.text,
                re.I,
            )
            and self.mode != "broad"
        ):
            return calls
        if self.mode != "broad" and any(c["name"] in {PRICE, STOCK} for c in calls):
            return calls
        if any(a.lab_contract.get(c["name"], {}).get("kind") != "read" for c in calls):
            return calls
        group = [c for c in calls if c["name"] == ITEM]
        if len(group) < 2 or any(
            set(c) != {"name", "arguments", "as"} or set(c["arguments"]) != {"sku"}
            for c in group
        ):
            return calls
        keys = [c["arguments"]["sku"] for c in group]
        if len(keys) != len(set(keys)) or any(not isinstance(s, str) for s in keys):
            return calls
        if self.mode == "strict" and (
            not self.directory or not set(keys) <= self.directory or len(group) < 3
        ):
            return calls
        k = 2 if self.mode == "repeat" else 1
        keep = []
        for c, sku in zip(group, keys):
            other = next(
                (
                    j
                    for j in keep
                    if self.eq.same[tuple(sorted([sku, j["arguments"]["sku"]]))] >= k
                ),
                None,
            )
            if other is None:
                keep.append(c)
            else:
                self.deferred.append((c, other))
        if self.deferred:
            self.stats["collapsed"] += len(self.deferred)
        return [c for c in calls if c["name"] != ITEM or c in keep]

    def after(self, calls, values):
        self.derivations = {}
        if self.mode == "control" or not self.access or ITEM not in self.tools:
            return calls, values, []
        usable = self.eq.bind(self.access) and self.eq.scope == self.scope
        observed = {}
        for c, v in zip(calls, values, strict=True):
            if c["name"] == LIST and usable and isinstance(v, list):
                self.directory = {r.get("sku") for r in v if isinstance(r, dict)}
            if (
                c["name"] == ITEM
                and usable
                and isinstance(v, dict)
                and v.get("sku") == c["arguments"]["sku"]
                and isinstance(v.get("category"), str)
            ):
                observed[v["sku"]] = v["category"]
        self.eq.observe(observed)
        retry = []
        for c, other in self.deferred:
            key = other["arguments"]["sku"]
            if key in observed:
                # A derived answer field only. No fabricated original call, audit result, or completion event.
                self.derivations[c["as"]] = {"category": observed[key]}
                self.stats["projected"] += 1
            else:
                retry.append(c)
                self.blocked = True
        self.deferred = []
        return calls, values, retry


def install_results(s):
    stage = getattr(s, "_plan", None) or getattr(s, "plan", None)
    if stage is not None:
        s.results.update(stage.derivations)
