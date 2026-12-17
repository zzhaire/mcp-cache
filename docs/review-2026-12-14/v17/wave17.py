"""Only join matching outstanding reads in a declared parallel group. Diagnostic only."""

from copy import deepcopy
from collections import Counter
from shop import TOOLS
from trial17 import check, local, run, patch, Path, sys


class Wave:
    def __init__(self):
        self.pending = {}
        self.memo = {}
        self.members = {}
        self.stats = Counter()
        self.open = False

    def reset(self):
        self.pending.clear()
        self.memo.clear()
        self.members.clear()
        self.open = True

    def collect(self, who, calls):
        if not self.open:
            return
        if any(
            c["name"] not in (*TOOLS, "ref_get_rate", "bank_get_balance") for c in calls
        ):
            self.reset()
            self.open = False
            return
        for c in calls:
            a, n = c["arguments"], c["name"]
            if n not in TOOLS or set(a) != {"sku"} or not isinstance(a["sku"], str):
                continue
            key = n, a["sku"]
            group = self.members.setdefault(key, set())
            if who in group:
                self.reset()
                self.open = False
                return
            group.add(who)
            self.pending[id(a)] = (a, key)

    def access(self, orig):
        def call(h, n, a, op):
            info = self.pending.pop(id(a), None)
            if (
                not info
                or info[0] is not a
                or info[1] != (n, a.get("sku"))
                or len(self.members[info[1]]) < 2
            ):
                return orig(h, n, a, op)
            self.open = False
            key = info[1]

            def binding():
                h.runtime._lapse_authorizations()
                spec = h.lab_contract.get(n, {})
                if (
                    spec.get("kind") != "read"
                    or spec.get("principal") != "shop"
                    or not h.subject_of(n)
                    or not h.tokens.get("shop")
                    or h.runtime._authorized_until.get("shop", 0) <= h.runtime.clock()
                ):
                    return None
                return (
                    h.scope,
                    h.scope_for(n),
                    h.subject_of(n),
                    h.tokens["shop"],
                    h.runtime.auth_epoch,
                    h.runtime.step,
                )

            b = binding()
            if b and key in self.memo and self.memo[key][0] == b:
                self.stats[n] += 1
                return deepcopy(self.memo[key][1])
            r = orig(h, n, a, op)
            if (
                b
                and b == binding()
                and isinstance(r, dict)
                and r.get("sku") == a["sku"]
                and "error" not in r
            ):
                self.memo[key] = (b, deepcopy(r))
            return r

        return call

    def factory(self, orig):
        def build(t):
            actor = orig(t)
            self.reset()
            groups = {g[0]: g for g in t.get("parallel", [])}
            active = []
            pos = 0

            def step(*a, **kw):
                nonlocal pos
                if not active:
                    self.reset()
                    active.extend(groups.get(pos, [pos]))
                    pos = active[-1] + 1
                i = active.pop(0)
                response, usage = actor(*a, **kw)
                if not response["done"]:
                    active.append(i)
                    if any(i in group for group in groups.values()):
                        self.collect(i, response["calls"])
                return response, usage

            return step

        return build


def joint(part, out):
    w = Wave()
    with (
        patch.object(check, "agent", w.factory(check.agent)),
        patch.object(local.Access, "call", w.access(local.Access.call)),
    ):
        run(part, "wave", out, w.stats)


if __name__ == "__main__":
    joint(sys.argv[1], Path(sys.argv[2]))
