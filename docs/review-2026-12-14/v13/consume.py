"""A single-decision view of the host's actual, publishable static values."""

import copy, json
from ours.publication import publishable


def key(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Ready:
    def __init__(self):
        self.records = {}

    def collect(self, runtime, items, identities):
        self.records.clear()
        for item, ident in zip(items, identities, strict=True):
            scope, name, args = json.loads(ident)
            if set(item) != {"call", "arguments", "values"} or not publishable(item):
                continue
            good, val = runtime.valid_read(ident)
            if not good or key(item) != key(
                dict(call=name, arguments=args, values=val)
            ):
                continue
            self.records[key(item)] = (runtime, ident)

    def available(self, display):
        out = {}
        for item in display:
            if not isinstance(item, dict):
                continue
            pair = self.records.get(key(item))
            if pair is None:
                continue
            runtime, ident = pair
            good, v = runtime.valid_read(ident)
            if good and key(item["values"]) == key(v):
                out[key([item["call"], item["arguments"]])] = copy.deepcopy(v)
        self.records.clear()
        return out


def split(calls, ready, contract, allow):
    """Only pre-approved public references, exact parameters and complete values."""
    if (
        not calls
        or not ready
        or any(
            contract.get(c["name"], {}).get("kind") != "read"
            or set(c) - {"name", "arguments", "as"}
            for c in calls
        )
    ):
        return [], [], calls
    fields = [c["as"] for c in calls if "as" in c]
    if len(set(fields)) != len(fields):
        return [], [], calls
    hit, values, missing = [], [], []
    for c in calls:
        n = c["name"]
        spec = contract[n]
        index = key([n, c["arguments"]])
        path = f"lab/{spec.get('app')}/{n}"
        if (
            path in allow
            and spec.get("principal", False) is None
            and spec.get("fresh_class") == "static"
            and spec.get("reads")
            and index in ready
        ):
            hit.append(c)
            values.append(copy.deepcopy(ready.pop(index)))
        else:
            missing.append(c)
    return hit, values, missing
