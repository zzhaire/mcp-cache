"""Pin exactly one successful fresh RPC to one pending demand in the virtual Lab."""

from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
from once import requested, BAL


@dataclass(frozen=True)
class Request:
    host: int
    base: str
    scope: str
    subject: str
    step: int
    turn: int
    now: float
    data_epoch: int
    account: str


def request(a, name, args):
    if name != BAL or set(args) != {"account"} or type(args["account"]) is not str:
        return
    rt = a.runtime
    s = a.lab_contract.get(name, {})
    if (
        a.dataset != "lab"
        or not getattr(rt, "supports_meta", False)
        or (
            s.get("kind"),
            s.get("app"),
            s.get("principal"),
            s.get("fresh_class"),
            s.get("reads"),
        )
        != ("read", "bank", "bank", "slow", ["bank/balance/{account}"])
        or not a.tokens.get("bank")
        or not a.subject_of(BAL)
    ):
        return
    return Request(
        id(a),
        a.scope,
        a.scope_for(name),
        a.subject_of(name),
        rt.step,
        rt.turn,
        rt.clock(),
        rt.data_epoch,
        args["account"],
    )


def stamp(a):
    until = a.runtime._authorized_until.get("bank")
    if a.tokens.get("bank") and until and isfinite(until) and until > a.runtime.clock():
        return (a.tokens["bank"], a.runtime.auth_epoch, until)


class Verified:
    def __init__(self):
        self.clear()

    def clear(self):
        self.pending = self.fetched = self.accepted = None

    def offer(self, a, q, candidates):
        self.clear()
        k = requested(q)
        if k and len(candidates) == 1:
            r = next(iter(candidates.values()))
            if r["arguments"] == dict(account=k):
                self.pending = request(a, r["name"], r["arguments"])

    def decide(self, response):
        proof = self.fetched
        self.clear()
        if (
            proof
            and response.get("calls")
            and response["calls"][0]
            == dict(name=BAL, arguments=dict(account=proof[0].account))
        ):
            self.accepted = proof

    def dispatch(self, a, name, args, call):
        plan, accepted = self.pending, self.accepted
        self.clear()
        if not (plan or accepted):
            return call(), False
        key = request(a, name, args)
        if key and accepted and (key, stamp(a)) == accepted[:2]:
            return deepcopy(accepted[2]), True
        if not key or plan != key:
            return call(), False
        # Do not accept a result merely because a token was refreshed.
        # Observe the successful wire read on the actual session that fetched it.
        send = a.invoke
        seen = None

        def observe(n, kw):
            nonlocal seen
            seen = None
            before = stamp(a)
            candidate = request(a, n, kw)
            reply = send(n, kw)
            if (
                before
                and candidate == key
                and reply.get("ok") is True
                and request(a, n, kw) == key
                and stamp(a) == before
            ):
                seen = (key, before, deepcopy(reply["value"]))
            return reply

        a.invoke = observe
        try:
            result = call()
        finally:
            a.invoke = send
        if (
            seen
            and seen == (request(a, name, args), stamp(a), result)
            and isinstance(result, dict)
            and set(result) == {"account", "balance"}
            and result["account"] == key.account
            and (
                type(result["balance"]) is int
                or type(result["balance"]) is float
                and isfinite(result["balance"])
            )
        ):
            self.fetched = seen
        return result, False
