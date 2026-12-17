"""Read fan-out trials for the isolated experiment. No control-channel input or knowledge of tasks."""

from contextlib import contextmanager
from unittest.mock import patch
from copy import deepcopy
import json
from exp_core.access import Access

# Never include identities, payments, orders, balances, or queries with bearer arguments.
ELIGIBLE = {
    "shop_list_items",
    "bank_list_accounts",
    "shop_get_item",
    "shop_get_stock",
    "shop_get_price",
    "shop_get_quote",
    "shop_get_bulk_price",
    "get_flight_cost",
    "compute_exchange_rate",
    "spotify__show_playlist_library",
    "spotify__show_album_library",
    "spotify__show_song",
    "get_details_by_id",
    "get_data_usage",
    "check_status_bar",
    "check_network_status",
}


def plan(a, n, args, mode):
    spec = a.lab_contract.get(n, {})
    if (
        a.dataset != "lab"
        or spec.get("kind") != "read"
        or n not in ELIGIBLE
        or "principal" not in spec
    ):
        return
    if not isinstance(args, dict) or any(
        any(k in str(arg).lower() for k in ["password", "token", "secret"])
        for arg in args
    ):
        return
    principal = spec["principal"]
    rt = a.runtime
    if principal and (
        not a.tokens.get(principal)
        or not a.subject_of(n)
        or rt._authorized_until.get(principal, 0) <= rt.clock()
    ):
        return
    if mode == "stationary" and spec.get("fresh_class") != "static":
        return
    binding = (
        a.scope,
        a.scope_for(n),
        a.subject_of(n),
        a.tokens.get(principal),
        rt.auth_epoch,
        rt.data_epoch,
    )
    extent = {
        "decision": (rt.turn, rt.step, rt.clock()),
        "turn": (rt.turn,),
        "segment": (),
        "stationary": (),
    }[mode]
    return (n, json.dumps(args, sort_keys=True), binding, extent)


class Segment:
    def __init__(self, mode):
        self.mode = mode
        self.reads = {}
        self.version = None

    def execute(self, a, n, args, fetch):
        stamp = (
            a.runtime.auth_epoch,
            a.runtime.data_epoch,
            a.runtime.stats.get("catalog_changes", 0),
        )
        spec = a.lab_contract.get(n, {})
        if stamp != self.version or spec.get("kind") != "read":
            self.reads.clear()
            self.version = stamp
        key = plan(a, n, args, self.mode)
        if key is not None and key in self.reads:
            return deepcopy(self.reads[key])
        try:
            value = fetch()
        except BaseException:
            self.reads.clear()
            raise
        if (
            key is not None
            and key == plan(a, n, args, self.mode)
            and (
                isinstance(value, list)
                or isinstance(value, dict)
                and "error" not in value
            )
        ):
            if len(self.reads) >= 128:
                self.reads.clear()
            self.reads[key] = deepcopy(value)
        return value


@contextmanager
def execution(mode):
    """Client adapter for negative controls. Logical requests and delivery auditing are retained."""
    if mode not in {"decision", "turn", "segment", "stationary"}:
        raise ValueError(mode)
    original = Access.call

    def execute(a, n, args, op):
        if not hasattr(a, "_segment28"):
            a._segment28 = Segment(mode)
        return a._segment28.execute(a, n, args, lambda: original(a, n, args, op))

    with patch.object(Access, "call", execute):
        yield
