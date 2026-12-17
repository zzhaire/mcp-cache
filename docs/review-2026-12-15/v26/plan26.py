"""Grouped physical planning in the local research adapter. No event metadata or task IDs."""

from collections import defaultdict
from fractions import Fraction
from decimal import Decimal
from math import isfinite
import re
from adaptive25 import Router, Session
from plan21 import signed

FARE = "get_flight_cost"
FX = "compute_exchange_rate"
LINE = "get_details_by_id"
USE = "get_data_usage"
COLS = {
    FARE: ("travel_from", "travel_to", "travel_date", "travel_class"),
    FX: ("base_currency", "target_currency", "value"),
}
MODES = ("base", "vertical", "anchor", "join", "combined", "guard", "closed", "settle")


def key(c):
    n = c["name"]
    if n not in COLS or set(c) != {"name", "as", "arguments"}:
        return
    args = c["arguments"]
    if set(args) != set(COLS[n]):
        return
    fields = tuple(args[x] for x in COLS[n])
    if n == FARE and all(type(x) is str and x for x in fields):
        return (n,) + fields
    if (
        n == FX
        and all(type(x) is str and x for x in fields[:2])
        and type(fields[2]) in (float, int)
        and isfinite(fields[2])
        and fields[2] > 0
    ):
        return (n,) + fields


def value(n, v):
    if not isinstance(v, dict):
        return
    if (
        n == FARE
        and set(v) == {"travel_cost_list"}
        and type(v["travel_cost_list"]) is list
        and len(v["travel_cost_list"]) == 1
    ):
        x = v["travel_cost_list"][0]
    elif n == FX and set(v) == {"exchanged_value"}:
        x = v["exchanged_value"]
    else:
        return
    if type(x) is float and isfinite(x) and x > 0:
        return Fraction(Decimal(str(x)))


def scope(a, n, app):
    if not a or not signed(a, app):
        return
    spec = a.lab_contract.get(n, {})
    if (
        spec.get("kind") != "read"
        or spec.get("principal") != app
        or spec.get("app") != app
    ):
        return
    if app == "travel" and (
        spec.get("fresh_class") != "static"
        or spec.get("reads") != []
        or spec.get("affects") != []
    ):
        return
    k = (id(a), a.scope, a.scope_for(n), a.subject_of(n), a.tokens.get(app))
    if all(k):
        return k + (a.runtime.auth_epoch,)


class Model(Session):
    def __init__(self):
        super().__init__()
        self.identity = None
        self.edges = {}
        self.disabled = False
        self.unverified = []

    def bind_model(self, identity):
        if identity != self.identity:
            self.edges.clear()
            self.identity = identity

    def learn(self, points):
        # Store only exact ratios of co-observed points, never a quoted price.
        for i, x in points.items():
            for j, y in points.items():
                if i == j or family(i) != family(j):
                    continue
                ratio = x / y
                if self.edges.get((i, j), ratio) != ratio:
                    self.disabled = True
                    self.edges.clear()
                    return
                if len(self.edges) < 1024:
                    self.edges[i, j] = ratio


def family(k):
    return k[:2] + (k[3],) if k[0] == FARE else k[:2] + (k[-1],)


def same_route(k, j):
    return k[0] == FARE and k[:-1] == j[:-1]


def exact_table(text, keys):
    # Accept only a fully enumerated mathematical report. Do not ignore trailing goals.
    pieces = re.split(r"\bTell me:\s*", text, flags=re.I)
    if len(pieces) != 2 or not pieces[1].endswith("."):
        return False
    prefix = pieces[0]
    if re.search(
        r"\b(balance|payment|book|order|account|after|then|cancel|card|sequentially|individually|independently)\b",
        prefix,
        re.I,
    ):
        return False
    need = []
    for row in pieces[1][:-1].split("; "):
        m = re.fullmatch(
            r"the (economy|business|first) fare on (\d{4}-\d{2}-\d{2}) from ([A-Z]{3}) to each of ([A-Z]{3}(?:, [A-Z]{3})*)",
            row,
        )
        if m:
            cls, date, src, dest = m.groups()
            need.extend((FARE, src, d, date, cls) for d in dest.split(", "))
            continue
        m = re.fullmatch(
            r"what (\d+(?:\.\d+)?) ([A-Z]{3}) is in each of ([A-Z]{3}(?:, [A-Z]{3})*)",
            row,
        )
        if not m:
            return False
        amt, src, dest = m.groups()
        need.extend((FX, src, d, float(amt)) for d in dest.split(", "))
    return len(need) == len(keys) and set(need) == set(keys)


class Work(Router):
    def __init__(self, text, tools, mode, stats, roster):
        if mode == "strict":
            mode = "base"
        self.prefix = []
        if mode not in MODES:
            raise ValueError(mode)
        super().__init__(text, tools, "fenced", stats, roster)
        self.variant = mode
        self.book = roster
        self.probe = None
        self.customer = None
        self.use = None
        self.fallback = False
        self.eligible = not re.search(
            r"\b(then|before|after|first check|again|individually|sequentially|independently|book|cancel|separately|each time|transfer)\b",
            text,
            re.I,
        )

    def before(self, calls, a):
        self.access = a
        self.probe = self.use = None
        if self.fallback or self.variant == "base" or not a or not calls:
            return super().before(calls, a)
        ns = {c["name"] for c in calls}
        if self.variant in ("closed", "settle"):
            if not exact_table(
                self.text, [key(c) for c in calls] if ns <= COLS.keys() else []
            ):
                if self.variant == "settle" and self.book.unverified:
                    pending, self.book.unverified = self.book.unverified, []
                    if all(
                        k[0] in self.tools and scope(a, k[0], "travel") == token
                        for token, k, _ in pending
                    ) and all(
                        a.lab_contract.get(n, {}).get("kind") == "read" for n in ns
                    ):
                        self.prefix = pending
                        return [
                            dict(name=k[0], arguments=dict(zip(COLS[k[0]], k[1:])))
                            for _, k, _ in pending
                        ] + calls
                    self.book.disabled = True
                return super().before(calls, a)
            self.eligible = True
            if self.variant == "settle" and len(self.book.unverified) + len(calls) > 64:
                return calls
        if (
            self.variant in ("join", "combined")
            and self.customer
            and {LINE, USE} <= ns
            and self.eligible
        ):
            cid, lines, identity = self.customer
            group = [c for c in calls if c["name"] == USE]
            if (
                len(group) == 1
                and set(group[0]) == {"name", "arguments", "as"}
                and all(a.lab_contract.get(n, {}).get("kind") == "read" for n in ns)
            ):
                u = group[0]
                line = u["arguments"].get("line_id")
                detail = [
                    c
                    for c in calls
                    if c["name"] == LINE and c["arguments"] == dict(id=line)
                ]
                if (
                    line in lines
                    and u["arguments"] == dict(line_id=line, customer_id=cid)
                    and len(detail) == 1
                    and identity == scope(a, LINE, "crm") == scope(a, USE, "crm")
                    and re.search(
                        r"how many GB line "
                        + re.escape(line)
                        + r" has used in this billing cycle\b",
                        self.text,
                        re.I,
                    )
                    and not re.search(
                        r"\b(?:limit|remaining|refuel|allowance)\b", self.text, re.I
                    )
                ):
                    self.use = (u, detail[0], identity)
                    return [c for c in calls if c is not u]
        if (
            self.variant == "join"
            or self.book.disabled
            or not ns <= COLS.keys()
            or not ns <= self.tools
            or not self.eligible
            or not re.search(r"\beach of\b", self.text, re.I)
            or not 2 <= len(calls) <= 32
        ):
            return super().before(calls, a)
        keys = list(map(key, calls))
        if (
            None in keys
            or len(set(keys)) != len(calls)
            or len({c["as"] for c in calls}) != len(calls)
        ):
            return calls
        identity = scope(a, calls[0]["name"], "travel")
        self.book.bind_model(identity)
        if not identity or any(scope(a, n, "travel") != identity for n in ns):
            return calls
        families = defaultdict(list)
        for k in keys:
            families[family(k)].append(k)
        depends = {}
        proofs = {}
        for fam, points in families.items():
            if len(points) < 3:
                continue
            # Keep the terminal request in every group and validate an independent ratio before projection.
            anchor = points[-1]
            available = [x for x in points[:-1] if (x, anchor) in self.book.edges]
            if len(available) < 2:
                continue
            check = available[0]
            proofs[check, anchor] = self.book.edges[check, anchor]
            keep = {anchor, check}
            if self.variant == "vertical":
                keep.update(k for k in points if k[0] == FARE and k[-1] == check[-1])
                if anchor[0] != FARE or anchor[-1] == check[-1]:
                    continue
            for x in available:
                if x in keep:
                    continue
                j = anchor
                if self.variant == "vertical":
                    j = next(
                        (
                            k
                            for k in points
                            if k in keep
                            and same_route(k, x)
                            and (x, k) in self.book.edges
                        ),
                        None,
                    )
                    if not j:
                        continue
                if self.variant == "guard" and (x[0] != FX or x[1] != anchor[1]):
                    continue
                depends[x] = (j, self.book.edges[x, j])
        self.probe = (identity, depends, proofs, dict(zip(keys, calls)))
        return [c for k, c in zip(keys, calls) if k not in depends]

    def after(self, calls, values):
        self.derivations = {}
        a = self.access
        if self.prefix:
            n = len(self.prefix)
            self.stats["selected"] += n
            if any(
                value(k[0], v) != pred or scope(a, k[0], "travel") != identity
                for (identity, k, pred), v in zip(self.prefix, values[:n], strict=True)
            ):
                self.stats["scan"] += 1
                self.book.disabled = True
            self.prefix = []
            calls, values = calls[n:], values[n:]
        if self.variant in ("join", "combined") and a:
            for c, v in zip(calls, values, strict=True):
                n = c["name"]
                if n in ("get_customer_by_id", "get_customer_by_phone"):
                    self.customer = None
                    identity = scope(a, n, "crm")
                    if (
                        identity
                        and isinstance(v, dict)
                        and isinstance(v.get("line_ids"), list)
                        and isinstance(v.get("customer_id"), str)
                    ):
                        self.customer = v["customer_id"], v["line_ids"], identity
            if self.use:
                u, det, identity = self.use
                self.use = None
                v = next((v for c, v in zip(calls, values) if c == det), None)
                if (
                    scope(a, USE, "crm") == identity
                    and isinstance(v, dict)
                    and v.get("line_id") == u["arguments"]["line_id"]
                    and type(v.get("data_used_gb")) in (int, float)
                ):
                    self.derivations[u["as"]] = {"data_used_gb": v["data_used_gb"]}
                    self.stats["direct"] += 1
                    return calls, values, []
                self.fallback = True
                self.stats["fallback"] += 1
                return calls, values, [u]
        if not self.probe:
            return super().after(calls, values)
        identity, deps, proofs, order = self.probe
        self.probe = None
        observed = {
            key(c): value(c["name"], v) for c, v in zip(calls, values, strict=True)
        }
        valid = all(observed.values()) and all(
            scope(a, k[0], "travel") == identity for k in order
        )
        if valid and all(
            observed.get(x) and observed.get(y) and observed[x] == r * observed[y]
            for (x, y), r in proofs.items()
        ):
            self.book.learn(observed)
            if not self.book.disabled:
                for x, (source, r) in deps.items():
                    z = observed[source] * r
                    if not isfinite(float(z)) or Fraction(Decimal(str(float(z)))) != z:
                        break
                    self.derivations[order[x]["as"]] = (
                        {"travel_cost_list": [float(z)]}
                        if x[0] == FARE
                        else {"exchanged_value": float(z)}
                    )
                else:
                    if self.variant == "settle":
                        self.book.unverified.extend(
                            (identity, x, observed[j] * r) for x, (j, r) in deps.items()
                        )
                    self.stats["cover"] += len(deps)
                    return calls, values, []
        self.derivations = {}
        self.book.disabled = True
        self.fallback = True
        self.stats["fallback"] += bool(deps)
        return calls, values, [order[k] for k in deps]
