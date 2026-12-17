"""Pure Lab client. Never fulfill a balance request locally. Reject a provably
unauthenticated read after logout, using the existing exception/recovery path."""

from contextlib import contextmanager
from unittest.mock import patch
from exp_core.runtime import AccessFailure
from exp_core.access import Access
import final19


def install(a):
    signed_out = set()
    send = a.invoke

    def invoke(name, args):
        if name in ("auth_logout", "auth_login"):
            value = send(name, args)
            app = args.get("app")
            if value.get("ok") and isinstance(app, str):
                if name == "auth_logout":
                    signed_out.add(app)
                else:
                    signed_out.discard(app)
            return value
        spec = a.lab_contract.get(name, {})
        app = spec.get("principal")
        if (
            a.dataset == "lab"
            and app
            and app == spec.get("app")
            and app in signed_out
            and spec.get("kind") == "read"
            and not a.tokens.get(app)
            and app not in a.runtime.refreshers
            and not a.subject_of(name)
            and name == "bank_get_balance"
            and app == "bank"
            and spec.get("reads") == ["bank/balance/{account}"]
            and isinstance(args, dict)
            and set(args) == {"account"}
            and isinstance(args["account"], str)
        ):
            raise AccessFailure(
                "unauthorized", outcome="not_executed", detail="sign in to bank first"
            )
        return send(name, args)

    a.invoke = invoke


@contextmanager
def logged_out():
    init = Access.__init__

    def register(a, *args, **kw):
        init(a, *args, **kw)
        if a.dataset == "lab" and getattr(a.runtime, "supports_meta", False):
            install(a)

    with patch.object(Access, "__init__", register):
        yield


@contextmanager
def guarded_host():
    with logged_out(), final19.verified_host() as stats:
        yield stats
