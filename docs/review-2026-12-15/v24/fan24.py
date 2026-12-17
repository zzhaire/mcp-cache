"""One live read for pre-dispatch subscribers. No access to future requests."""

from plan24 import ITEM, BAL, PRICE, STOCK
import re


class Flight:
    def __init__(self):
        self.queue = {}

    def clear(self):
        self.queue.clear()


def identity(a, c):
    n = c["name"]
    app = a.lab_contract.get(n, {}).get("principal")
    if app not in ("bank", "shop") or a.lab_contract[n].get("kind") != "read":
        return
    fields = (id(a), a.scope, a.scope_for(n), a.subject_of(n), a.tokens.get(app))
    if all(fields) and a.runtime._authorized_until.get(app, 0) > a.runtime.clock():
        return fields + (a.runtime.auth_epoch, n, tuple(sorted(c["arguments"].items())))


class Fan:
    def __init__(self, text, tools, mode, stats, roster):
        self.plan = self
        self.text = text
        self.tools = tools
        self.flight = roster
        self.mode = mode
        self.stats = stats
        self.derivations = {}
        self.leaders = {}
        self.follow = []

    def before(self, calls, a):
        self.access = a
        a._flight24 = self.flight
        if (
            not calls
            or not a.lab_contract
            or "same user" not in self.text.lower()
            or re.search(
                r"\b(then|again|before|after|repeat|recheck)\b", self.text, re.I
            )
            or any(
                c["name"] not in self.tools
                or a.lab_contract.get(c["name"], {}).get("kind") != "read"
                for c in calls
            )
        ):
            self.flight.clear()
            return calls
        keep = []
        for c in calls:
            n = c["name"]
            field = {
                ITEM: "category",
                BAL: "balance",
                PRICE: "price",
                STOCK: "stock",
            }.get(n)
            if (
                not field
                or (self.mode == "products" and n == BAL)
                or set(c) != {"name", "arguments", "as"}
                or set(c["arguments"]) != {"account" if n == BAL else "sku"}
                or not all(isinstance(v, str) for v in c["arguments"].values())
                or not (k := identity(a, c))
            ):
                keep.append(c)
                continue
            if k in self.flight.queue and self.flight.queue[k][0] is not self:
                self.follow.append((c, k, self.flight.queue[k][1]))
            else:
                box = {}
                self.leaders[c["as"]] = (k, box)
                self.flight.queue[k] = (self, box)
                keep.append(c)
        # Scripted actor needs an actual step to carry any follower results.
        if not keep and self.follow:
            keep.append(self.follow.pop(0)[0])
        return keep

    def after(self, calls, values):
        self.derivations = {}
        self.flight.clear()
        retry = []
        for c, v in zip(calls, values, strict=True):
            entry = self.leaders.get(c.get("as"))
            if (
                entry
                and isinstance(v, dict)
                and "error" not in v
                and entry[0] == identity(self.access, c)
                and c["arguments"].items() <= v.items()
            ):
                entry[1].update(v)
        for c, k, v in self.follow:
            if v and identity(self.access, c) == k:
                self.derivations[c["as"]] = v.copy()
                self.stats["cover"] += 1
            else:
                retry.append(c)
        self.follow = []
        self.leaders.clear()
        return calls, values, retry
