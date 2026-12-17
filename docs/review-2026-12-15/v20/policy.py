"""Isolated diagnostic policies only. Never persist values or credentials."""

from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch
from exp_core.access import Access
from exp_core import runner
import final19

DIR = {"bank_list_accounts": "bank", "shop_list_items": "shop"}
DETAIL = {"shop_get_item": "shop"}
TRAVEL = {"get_flight_cost": "travel", "compute_exchange_rate": "travel"}
ARMS = {
    "directory": DIR,
    "static": {**DIR, **DETAIL, **TRAVEL},
    "private": DIR,
    "live": {},
}


@contextmanager
def experiment(mode):
    if mode == "live":
        yield
        return
    if mode == "guard":
        from guard import logged_out

        with logged_out():
            yield
        return
    allowed = ARMS[mode]
    invoke, wire = Access.call, runner.MCP.tool
    catalog = None
    cache = {}
    version = None
    granted = set()

    def observe(m, name, args, control=False):
        nonlocal catalog, version
        v = wire(m, name, args, control)
        if name == "benchmark_init":
            cache.clear()
            granted.clear()
            catalog = version = None
        if name == "lab_list_tools":
            catalog = v.get("cacheScope")
        if name in ("lab_advance", "lab_note", "lab_list_tools"):
            ver = v.get("version" if name == "lab_list_tools" else "catalog_version")
            if ver != version:
                cache.clear()
            version = ver
            granted.clear()
            if catalog == "private" and isinstance(ver, str):
                # Candidate only. A suffix is ambiguous if a version itself contains '+'.
                for app, token in (args.get("credentials") or {}).items():
                    if ver.endswith("+" + app) and ver.count("+") == 1:
                        granted.add((app, token))
        return v

    def read(a, n, args, op):
        app = allowed.get(n)
        spec = a.lab_contract.get(n, {})
        if not app or spec.get("principal") != app or spec.get("kind") != "read":
            return invoke(a, n, args, op)

        def key():
            rt = a.runtime
            token = a.tokens.get(app)
            if not (
                token
                and a.subject_of(n)
                and a.scope_for(n)
                and rt._authorized_until.get(app, 0) > rt.clock()
            ):
                return None
            import json

            return (
                id(a),
                a.scope,
                a.scope_for(n),
                a.subject_of(n),
                token,
                rt.auth_epoch,
                version,
                n,
                json.dumps(args, sort_keys=True),
            )

        k = key()
        if k and k in cache and (mode != "private" or (app, k[4]) in granted):
            return deepcopy(cache[k])
        v = invoke(a, n, args, op)
        k = key()
        if k and (
            isinstance(v, list)
            or isinstance(v, dict)
            and "error" not in v
            or isinstance(v, (int, float))
        ):
            cache[k] = deepcopy(v)
        return v

    with patch.object(Access, "call", read), patch.object(runner.MCP, "tool", observe):
        yield
