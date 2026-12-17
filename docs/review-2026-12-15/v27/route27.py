"""Experimental online policies. Input is current batch and observations, never a test label."""

from collections import Counter
from adaptive25 import Router, Session, ITEM, ACCOUNTS, LIST, BAL, DIR, index

import re

SOURCE = "supervisor__show_profile"
SECRET = "supervisor__show_account_passwords"
RATE = "ref_get_rate"
ROUTES = (
    "fast",
    "confirm",
    "bracket",
    "fixed",
    "shield",
    "plain",
    "intent",
    "payguard",
    "verified",
)


class Memory(Session):
    def __init__(self):
        super().__init__()
        self.bank_seen = self.shop_seen = 0
        self.bank_epoch = self.shop_epoch = None
        self.bank_ids = ()
        self.batches = Counter()
        self.suspended = set()

    def renew(self, a):
        bank = self.bind(a)
        shop = self.shop(a)
        if self.bank_epoch != self.scope:
            self.bank_epoch = self.scope
            self.bank_seen = 0
            self.bank_ids = ()
        if self.shop_epoch != self.epoch:
            self.shop_epoch = self.epoch
            self.shop_seen = 0
            self.batches.clear()
        return bank, shop


class Plan(Router):
    def __init__(self, text, tools, mode, stats, roster):
        if mode not in ROUTES:
            raise ValueError(mode)
        super().__init__(text, tools, "fenced", stats, roster)
        self.policy = mode
        self.static_only = mode in ("shield", "plain", "intent", "payguard", "verified")
        self.snapshot = None
        self.tally = None
        self.pending = []
        self.passthrough = False

    def allow_shortcut(self, a):
        if self.policy in ("plain", "verified"):
            return False
        if self.policy == "payguard" and re.search(
            r"(?i)\b(?:balance|payment|venmo|funds|transaction|money)\b", self.text
        ):
            return False
        if self.policy == "intent":
            return self.text.lower().endswith("tell me whether it went through.")
        return True

    def choose(self, method, calls):
        if self.tally is not None:
            self.tally(method, len(calls))
        return calls

    def before(self, calls, a):
        self.access = a
        self.derivations = {}
        if not a or not calls or self.passthrough:
            return self.choose("original", calls)
        s = self.session
        ns = {c["name"] for c in calls}
        if (
            ns <= {SOURCE, SECRET}
            and self.allow_shortcut(a)
            and self.skip_discovery(calls, a)
        ):
            self.stats["discovery"] += 1
            return self.choose("signed", [])
        if self.policy == "verified" and ns <= {SOURCE, SECRET}:
            return self.choose("identity_live", calls)
        if self.policy == "verified" and ns <= {RATE, "ref_list_currencies"}:
            return self.choose("public", calls)
        if not ns <= (set(DIR) | {BAL, ITEM, RATE}) or not ns <= self.tools:
            return self.choose("original", calls)
        if not ns & {ACCOUNTS, LIST, ITEM} or not {ACCOUNTS, ITEM} & self.tools:
            return self.choose("live", calls)
        if (
            self.static_only
            or self.risk
            or not (self.all or self.names)
            or any(a.lab_contract.get(n, {}).get("kind") != "read" for n in ns)
        ):
            return self.choose("live", calls)
        bank, shop = s.renew(a)
        if s.unsafe:
            return self.choose("unstable", calls)
        need = 1 if self.policy in ("fast", "bracket") else 2
        # Evaluate only the current collection, using complete, matching earlier observations.
        if ns <= DIR and all(
            set(c) == {"name", "arguments"} and not c["arguments"] for c in calls
        ):
            drop = set()
            if self.policy in ("fast", "confirm"):
                if (
                    ACCOUNTS in ns
                    and self.all
                    and bank
                    and s.bank_seen >= need
                    and s.route
                    and set(s.route) == set(s.bank_ids)
                    and ACCOUNTS not in s.suspended
                ):
                    drop.add(ACCOUNTS)
                if (
                    LIST in ns
                    and shop
                    and self.names
                    and s.shop_seen >= need
                    and all(k in s.routes for k in self.names)
                    and LIST not in s.suspended
                ):
                    drop.add(LIST)
            if drop:
                self.stats["bound_rosters"] += int(ACCOUNTS in drop)
                self.stats["direct"] += int(LIST in drop)
                return self.choose(
                    {
                        frozenset({LIST}): "shop_route",
                        frozenset({ACCOUNTS}): "bank_route",
                        frozenset({LIST, ACCOUNTS}): "joint_route",
                    }[frozenset(drop)],
                    [c for c in calls if c["name"] not in drop],
                )
            return self.choose("directory", calls)
        if not shop or not self.vector or ITEM in s.suspended:
            return self.choose("live", calls)
        group = [c for c in calls if c["name"] == ITEM]
        if len(group) < 2 or any(
            set(c) != {"name", "arguments", "as"} or set(c["arguments"]) != {"sku"}
            for c in group
        ):
            return self.choose("live", calls)
        keys = [c["arguments"]["sku"] for c in group]
        if len(set(keys)) != len(keys) or not all(isinstance(k, str) for k in keys):
            return self.choose("live", calls)
        # Only suppress an interior point when real reads on both sides represent the same class.
        # Negative control 'fast' permits a single real point per previously observed class.
        keep = set()
        known = {}
        for k in keys:
            if s.trials[k] < need or k not in s.classes:
                keep.add(k)
            else:
                known.setdefault(s.classes[k][1], []).append(k)
        for group_keys in known.values():
            keep.add(group_keys[0])
            if self.policy in ("bracket", "fixed"):
                keep.add(group_keys[-1])
        if self.policy == "fixed":
            # Require a previously observed complete joint group before any projection.
            if not s.batches[tuple(keys)]:
                keep.update(keys)
        self.pending = [c for c in group if c["arguments"]["sku"] not in keep]
        if not self.pending:
            return self.choose("live", calls)
        self.snapshot = s.epoch
        return self.choose(
            "bracket" if self.policy in ("fixed", "bracket") else "class",
            [c for c in calls if c not in self.pending],
        )

    def after(self, calls, values):
        self.derivations = {}
        s = self.session
        a = self.access
        if not a or self.static_only or not {ACCOUNTS, ITEM} & self.tools:
            return calls, values, []
        _, shop = s.renew(a)
        keys = []
        for c, v in zip(calls, values, strict=True):
            n = c["name"]
            if isinstance(v, dict) and "error" in v:
                s.unsafe = True
            if n in (BAL, ACCOUNTS):
                s.observe(a, n, c["arguments"], v)
                if n == ACCOUNTS:
                    ids = tuple(s.names or [])
                    if s.bank_ids and ids != s.bank_ids:
                        s.suspended.add(ACCOUNTS)
                    s.bank_ids = ids
                    s.bank_seen += int(bool(ids))
            if n == LIST and shop:
                actual = index(v)
                if not actual or (s.routes and actual != s.routes):
                    s.unsafe = True
                s.routes = actual
                s.shop_seen += int(bool(actual))
            if n == ITEM and shop:
                s.update(v)
                if not isinstance(v, dict) or v.get("sku") != c["arguments"].get("sku"):
                    s.unsafe = True
                keys.append(c["arguments"]["sku"])
        if keys and not self.pending and not s.unsafe:
            s.batches[tuple(keys)] += 1
        if self.pending:
            rem, self.pending = self.pending, []
            if not keys or s.unsafe or not shop or self.snapshot != s.epoch:
                self.stats["fallback"] += 1
                self.passthrough = True
                return calls, values, rem
            for c in rem:
                self.derivations[c["as"]] = {
                    "category": s.classes[c["arguments"]["sku"]][1]
                }
                self.stats["cover"] += 1
        return calls, values, []
