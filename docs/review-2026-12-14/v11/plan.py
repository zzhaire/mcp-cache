"""Task-local routing hints for the lab. No cached protected fields in the planner."""

import re
import copy
from collections import Counter

LIST = "shop_list_items"
ITEM = "shop_get_item"
BAL = "bank_get_balance"
PUBLIC = ("ref_list_currencies", "ref_get_rate")
ARMS = ("current", "private", "shared", "unpin", "protected")
# Narrow, literal grammar for named point queries, never collection requests.
QUERY = re.compile(
    r"\bcategory of the shop items? named ([A-Za-z0-9-]+(?: and [A-Za-z0-9-]+)*?)(?=[.;,]| and the |$)",
    re.I,
)


def targets(text):
    # An audience description is not itself a request to enumerate a catalog.
    text = re.sub(r"\bfor the [a-z]+ summary:\s*", "", text, flags=re.I)
    if not text.isascii() or re.search(
        r"\b(?:directory|catalog|list|inventory|enumerate|all (?:shop )?items|receipt|excluding|except|instead|without|before|after|then|twice|refresh|skip|never)\b",
        text,
        re.I,
    ):
        return ()
    hits = QUERY.findall(text)
    if len(hits) != 1:
        return ()
    names = tuple(s.casefold() for s in re.split(" and ", hits[0], flags=re.I))
    return names if len(set(names)) == len(names) else ()


def index(items):
    if not isinstance(items, list) or not items:
        return {}
    result = {}
    seen = set()
    for row in items:
        if (
            not isinstance(row, dict)
            or set(row) != {"name", "sku"}
            or not all(isinstance(x, str) and x.strip() for x in row.values())
        ):
            return {}
        name = row["name"].casefold()
        if name in result or row["sku"] in seen:
            return {}
        seen.add(row["sku"])
        result[name] = row["sku"]
    return result


class Planner:
    def __init__(self, arm):
        assert arm in ARMS
        self.arm = arm
        self.host = None
        self.stats = Counter()
        self.scope = None
        self.actor = None
        self.turn = -1
        self.text = ""
        self.pending = {}
        self.principal = None
        self.reset()

    def reset(self):
        self.routes = {}
        self.responses = {}  # used only by deliberately unsafe isolated comparison
        # A session refresh clears reusable data. Keep this turn's validation
        # requirements until all of its live detail requests have returned.

    def bind(self, host):
        self.host = host
        rt = host.runtime
        rt._lapse_authorizations()
        key = (
            host.scope,
            host.scope_for(LIST),
            host.subject_of(LIST),
            host.tokens.get("shop"),
            rt.auth_epoch,
        )
        if key != self.scope:
            self.reset()
            self.scope = key
        specs = [host.lab_contract.get(n, {}) for n in (LIST, ITEM)]
        ok = (
            all(key[:4])
            and host.scope_for(ITEM) == key[1]
            and host.subject_of(ITEM) == key[2]
            and rt._authorized_until.get("shop", 0) > rt.clock()
            and all(
                s.get("kind") == "read"
                and s.get("principal") == "shop"
                and s.get("fresh_class") == "static"
                for s in specs
            )
        )
        if not ok:
            self.reset()
        return ok

    def start(self, turn, actor, text):
        if turn != self.turn:
            self.pending = {}
            self.principal = None
            self.turn = turn
        self.actor = actor if self.arm == "private" else None
        self.text = text

    def filter(self, calls):
        if self.arm not in ("shared", "private") or not calls or self.host is None:
            return calls
        lists = [c for c in calls if c["name"] == LIST]
        if (
            len(lists) != 1
            or lists[0]["arguments"]
            or set(lists[0]) - {"name", "arguments"}
        ):
            return calls
        if any(
            c["name"] not in (LIST, "bank_list_accounts", "ref_list_currencies")
            for c in calls
        ):
            return calls
        if not self.bind(self.host):
            return calls
        names = targets(self.text)
        lookup = self.routes.get(self.actor, {})
        if not names or not all(n in lookup for n in names):
            return calls
        self.pending = {lookup[n]: n for n in names}
        self.stats["planned"] += len(names)
        self.principal = self.scope[:3]
        self.stats["avoided"] += 1
        return [c for c in calls if c["name"] != LIST]

    def intercept(self, original):
        def call(host, name, args, op):
            self.host = host
            if name not in (LIST, ITEM):
                if name in ("auth_login", "auth_logout") and args.get("app") == "shop":
                    self.reset()
                return original(host, name, args, op)
            eligible = self.bind(host)
            before = self.scope
            sku = args.get("sku")
            if (
                self.pending
                and name == ITEM
                and (self.scope[:3] != self.principal or sku not in self.pending)
            ):
                self.reset()
                self.stats["mismatch"] += 1
                raise ValueError("active lookup no longer matches this request")
            key = (name, sku)
            if eligible and self.arm == "protected" and key in self.responses:
                self.stats["unsafe_hits"] += 1
                return copy.deepcopy(self.responses[key])
            expected = self.pending.get(sku) if name == ITEM else None
            try:
                result = original(host, name, args, op)
            except Exception:
                self.reset()
                raise
            if expected is not None:
                if (
                    (host.scope, host.scope_for(LIST), host.subject_of(LIST))
                    != self.principal
                    or not isinstance(result, dict)
                    or result.get("sku") != sku
                    or not isinstance(result.get("name"), str)
                    or result["name"].casefold() != expected
                    or "category" not in result
                ):
                    self.reset()
                    self.stats["mismatch"] += 1
                    raise ValueError(
                        "name mismatch: discard plan and rediscover before answering"
                    )
                self.stats["verified"] += 1
                self.pending.pop(sku, None)
            if eligible and self.bind(host) and self.scope == before:
                if name == LIST:
                    self.routes[self.actor] = index(result)
                if (
                    self.arm == "protected"
                    and isinstance(result, (list, dict))
                    and "error" not in result
                ):
                    self.responses[key] = copy.deepcopy(result)
            return result

        return call
