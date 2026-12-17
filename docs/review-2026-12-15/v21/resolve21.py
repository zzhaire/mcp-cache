"""Speculative binding only for point queries with a verifiable self-identifying result."""

import re
from plan import targets
from plan21 import call, signed

ITEM = "shop_get_item"
LIST = "shop_list_items"


class Resolver:
    def __init__(self, q, stats):
        self.names = targets(q)
        self.stats = stats
        self.state = None

    def rewrite(self, calls, a):
        if self.state == "armed":
            ids = [c["arguments"].get("sku") for c in calls if c["name"] == ITEM]
            if ids != ["sku-" + x for x in self.names]:
                # A different binding is required. Restore a real list operation first.
                self.state = "recover"
                self.original = calls
                return [call(LIST)]
            self.state = "checking"
            return calls
        if self.state is not None or not self.names or not signed(a, "shop"):
            return calls
        if not all(re.fullmatch("[a-z][a-z0-9-]{0,35}", n) for n in self.names):
            return calls
        if calls.count(call(LIST)) != 1 or not all(
            c["name"] in {LIST, "bank_list_accounts", "ref_list_currencies"}
            for c in calls
        ):
            return calls
        self.state = "armed"
        self.stats["direct"] += 1
        return [c for c in calls if c["name"] != LIST]

    def result(self, calls, results):
        if self.state == "recover":
            self.state = "done"
            self.stats["fallback"] += 1
            return calls, results, self.original
        if self.state == "checking":
            self.state = "done"
            for c, v in zip(calls, results):
                if c["name"] == ITEM and (
                    not isinstance(v, dict)
                    or v.get("sku") != c["arguments"]["sku"]
                    or not isinstance(v.get("name"), str)
                    or "sku-" + v["name"].casefold() != v["sku"]
                    or "category" not in v
                ):
                    self.stats["fallback"] += 1
                    return [], [], [call(LIST)] + calls
        return calls, results, []
