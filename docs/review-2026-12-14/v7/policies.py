"""Experimental, approximate bank read policies, for synthetic tests only.

Never inserted into the default scheduler. Stored values do not enter the
publication channel or M4. All age limits run from the last real observation.
"""

from dataclasses import dataclass
import re

BAL = "bank_get_balance"
ARMS = ("fresh", "ttl1", "ttl4", "first", "two", "stable", "one", "tail", "half")
CURRENT = re.compile(
    r"\b(?:now|latest|current(?:ly)?|again|confirm|re-?check|refresh|deposit\w*|once more|in (?:that )?order|then|after|before|transfer|move|pay|withdraw\w*|send|verify|live|real.time|twice)\b",
    re.I,
)


@dataclass(frozen=True)
class Entry:
    value: int
    turn: int
    time: float
    stable: int


class Window:
    def __init__(self, arm):
        assert arm in ARMS
        self.arm = arm
        self.items = {}
        self.turn = None
        self.until = -1
        self.hits = 0
        self.changes = 0
        self.candidates = set()

    def invalidate(self):
        self.items.clear()
        self.checked = 0

    def begin(self, turn):
        if self.turn != turn:
            self.turn = turn
            self.checked = 0
            self.served = 0
            self.seen = set()
            self.block = False

    def barrier(self):
        self.invalidate()
        self.block = True

    def take(self, key, now, eligible=True):
        repeated = key in self.seen
        self.seen.add(key)
        entry = self.items.get(key)
        if self.arm == "fresh" or entry is None or self.block or not eligible:
            return None
        age = self.turn - entry.turn
        if age < 0 or not 0 <= now - entry.time <= 180:
            return None
        if self.arm.startswith("ttl"):
            if age > int(self.arm[-1]):
                return None
        else:
            if repeated or age == 0 or age > 4 or self.turn <= self.until:
                return None
            if self.checked < (2 if self.arm in ("two", "one") else 1):
                return None
            if self.arm in ("tail", "half") and (
                age != 1 or key not in self.candidates
            ):
                return None
            if self.arm == "tail" and self.served:
                return None
            if self.arm == "stable" and entry.stable < 2:
                return None
            if self.arm == "one" and self.served >= 1:
                return None
        self.served += 1
        self.hits += 1
        return entry.value

    def observe(self, key, value, now):
        prior = self.items.get(key)
        same = prior is not None and prior.value == value
        if prior is not None and not same:
            self.changes += 1
            if self.arm not in ("fresh", "ttl1", "ttl4"):
                self.invalidate()
                self.until = self.turn + 1
        if len(self.items) >= 32 and key not in self.items:
            del self.items[next(iter(self.items))]
        streak = prior.stable + int(prior.turn != self.turn) if same else 1
        self.items[key] = Entry(value, self.turn, now, streak)
        self.checked += 1

    def eligible_batch(self, text, calls):
        if self.arm.startswith("ttl"):
            return True
        balances = [c["arguments"].get("account") for c in calls if c["name"] == BAL]
        if self.arm in ("tail", "half"):
            # Never reorder. Only use the requested suffix if the prefix has
            # already been dispatched in this batch.
            n = 1 if self.arm == "tail" else len(balances) // 2
            self.candidates = set(balances[-n:]) if n else set()
        return (
            text.isascii()
            and not CURRENT.search(text)
            and len(balances) >= (3 if self.arm in ("two", "one") else 2)
            and len(balances) == len(set(balances))
            and all(
                c["name"]
                in (
                    BAL,
                    "bank_list_accounts",
                    "ref_get_rate",
                    "ref_list_currencies",
                    "shop_get_stock",
                    "shop_get_price",
                    "shop_get_item",
                    "shop_list_items",
                    "shop_list_orders",
                )
                for c in calls
            )
        )
