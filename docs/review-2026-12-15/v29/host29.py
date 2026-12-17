"""Opt-in lab Host experiment. Original unified_team configuration and model input.
No identifiers, fixture events, verdicts or shadow responses are used for decisions."""

from contextlib import contextmanager
from unittest.mock import patch
from exp_core import runner
import re
from ours.publication import _named
from exp_core.access import Access
from exp_core.scheduler import Scheduler

BAL = "bank_get_balance"
FUNDS = {
    BAL,
    "bank_list_transfers",
    "get_credit_card_balance",
    "venmo__show_venmo_balance",
}
PROFILE = "supervisor__show_profile"
PRODUCT = {"shop_get_item", "shop_list_items"}
PUBLIC = {"ref_get_rate", "ref_list_currencies"}
SECRET = "supervisor__show_account_passwords"
MODES = ("guarded", "narrow", "funds", "target", "protected", "strict")


def window(rt):
    return rt.turn, rt.step, rt.clock(), rt.auth_epoch, rt.data_epoch, rt._delivery


def classify(mode, tool, protected):
    if mode == "narrow":
        return tool == BAL
    if tool in FUNDS or tool == PROFILE:
        return True
    if mode == "funds":
        return False
    if mode == "target":
        return tool in PRODUCT or tool in {"get_flight_cost", "compute_exchange_rate"}
    if mode == "guarded":
        return protected or tool == SECRET
    if mode == "protected":
        return protected
    return tool not in PUBLIC


@contextmanager
def install(mode):
    mode, _, prefilter = mode.partition("_")
    if mode not in MODES or prefilter not in ("", "first", "named", "intent", "single"):
        raise ValueError(mode)
    metadata = Access._lab_meta

    def local_meta(a, name, arguments, spec):
        meta = metadata(a, name, arguments, spec)
        if mode == "guarded" and name == SECRET:
            meta["fresh_class"] = "strict"
        return meta

    begin = Access.__init__
    task = runner.run_task
    advance = Scheduler.advance_step
    choose = runner.choose_prefetch
    call = Access.call
    store = Scheduler._store_read
    confirm = Scheduler._confirmed
    active = None

    def select(history, text, turn, is_valid, limit, **opts):
        picked = choose(history, text, turn, is_valid, limit, **opts)
        if not prefilter or not picked or not active:
            return picked
        normal = []
        live = []
        for key in picked:
            rec = history[key]
            tool = rec["name"]
            spec = active.lab_contract.get(tool, {})
            if (
                not classify(mode, tool, bool(spec.get("principal")))
                and spec.get("fresh_class") != "volatile"
            ):
                normal.append(key)
            elif _named(rec["arguments"], text):
                live.append(key)
        if prefilter == "first":
            return picked[:1]
        if prefilter == "named":
            return normal + live[:1]
        if prefilter == "single":
            return normal + (live if len(live) == 1 and len(picked) == 1 else [])
        # Predict the first demand from explicitly named objects. Generic collections
        # and unbound identifiers should wait for an actual call.
        if not live:
            return normal

        def position(key):
            words = history[key]["arguments"].values()
            return max(text.lower().find(x.lower()) for x in words)

        key = min(live, key=position)
        if re.search(r"(?i)\b(?:every|all|list|each)\b", text[: position(key)]):
            return normal
        return normal + [key]

    def init(a, *args, **kw):
        nonlocal active
        begin(a, *args, **kw)
        if a.dataset == "lab" and isinstance(a.runtime, Scheduler):
            active = a
            a.runtime._delivery = 0
            a.runtime._planning = True

    def step(rt):
        rt._planning = True
        return advance(rt)

    def execute(*args, **kw):
        generate = runner.generate

        def decision(*params, **options):
            result = generate(*params, **options)
            if active:
                active.runtime._planning = False
            return result

        with patch.object(runner, "generate", decision):
            return task(*args, **kw)

    def dispatch(a, n, args, op):
        rt = a.runtime
        try:
            return call(a, n, args, op)
        finally:
            if a is active and not rt._planning:
                rt._delivery += 1

    def save(rt, identity, value, info, scope, name, latency_ms):
        store(rt, identity, value, info, scope, name, latency_ms)
        entry = rt._entries["M2"].get(identity)
        if entry is not None and active and active.runtime is rt:
            entry.extra["observed"] = window(rt)
            entry.extra["origin"] = rt._planning

    def usable(rt, entry):
        if not confirm(rt, entry):
            return False
        if not active or active.runtime is not rt or entry.module != "M2":
            return True
        n = entry.extra.get("tool")
        owners = [tag[5:] for tag in entry.tags if tag.startswith("auth:")]
        if classify(mode, n, bool(owners)):
            # No reuse after a logical operation. A paid prefetch may cover only
            # its immediate first demand in the same virtual observation window.
            return entry.extra.get("origin", False) and entry.extra.get(
                "observed"
            ) == window(rt)
        if owners and (rt._planning or mode != "narrow"):
            return all(rt._sign_in_fresh(x) for x in owners)
        return True

    with (
        patch.object(Access, "_lab_meta", local_meta),
        patch.object(runner, "choose_prefetch", select),
        patch.object(Access, "__init__", init),
        patch.object(Access, "call", dispatch),
        patch.object(runner, "run_task", execute),
        patch.object(Scheduler, "advance_step", step),
        patch.object(Scheduler, "_store_read", save),
        patch.object(Scheduler, "_confirmed", usable),
    ):
        yield
