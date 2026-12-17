"""Decline dispatch of expired lab sessions. Reuse the existing bounded recovery path."""

import math
from exp_core.runtime import AccessFailure


def attach(access, stats):
    rt = access.runtime
    if access.dataset != "lab" or not getattr(rt, "supports_meta", False):
        return
    deadlines = {}
    raw, keyed = access.invoke, access.invoke_keyed

    def guard(name, args):
        spec = access.lab_contract.get(name, {})
        app = spec.get("principal")
        if (
            not app
            or spec.get("kind") not in ("read", "write")
            or app != spec.get("app")
        ):
            return
        if (
            app not in deadlines
            or app not in rt.refreshers
            or rt.policy["recovery"]["auth"] != "refresh_then_retry_once"
        ):
            return
        token, subject, until = deadlines[app]
        if (
            token is access.tokens.get(app)
            and access.subject_of(name) == subject
            and rt.clock() >= until
        ):
            # Local refusal, no reply invented and no extra retry slot.
            deadlines.pop(app, None)
            stats["expired"] += 1
            stats["expired_" + name] += 1
            raise AccessFailure(
                "unauthorized", outcome="not_executed", detail="local session expiry"
            )

    def invoke(name, args):
        guard(name, args)
        if name in ("auth_login", "auth_logout"):
            deadlines.pop(args.get("app"), None)
        start = rt.clock()
        reply = raw(name, args)
        if name == "auth_login" and reply.get("ok"):
            app = args.get("app")
            c = reply.get("credential_contract") or {}
            v = reply.get("value")
            ttl = c.get("valid_for_seconds")
            if (
                isinstance(app, str)
                and isinstance(v, dict)
                and v.get("app") == app
                and isinstance(v.get("session"), str)
                and v["session"]
                and c.get("subject") == app + "+" + str(args.get("username"))
                and type(ttl) in (float, int)
                and math.isfinite(ttl)
                and ttl > 0
            ):
                deadlines[app] = (v["session"], c["subject"], start + ttl)
        return reply

    def send(name, args, key):
        guard(name, args)
        return keyed(name, args, key)

    access.invoke = invoke
    if keyed:
        access.invoke_keyed = send
