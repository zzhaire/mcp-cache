"""A single outstanding read, valid only for the same observation in Lab virtual time."""

from copy import deepcopy
import re

BAL = "bank_get_balance"


def requested(q):
    # Deliberately reject compound, historical, multiple-read and conditional requests.
    m = re.fullmatch(
        r"(?:(?:Deposits keep arriving|A deposit may have arrived)\. )?(?:What is|Check|Confirm) the ([a-z][a-z0-9_-]{0,39}) balance (?:now|again|once more)[.?]",
        q,
    )
    if m and m[1] not in {"total", "previous", "current", "old", "new", "my"}:
        return m[1]


class Outstanding:
    def __init__(self):
        self.clear()

    def clear(self):
        self.pending = self.ready = None

    def signature(self, a, account):
        rt = a.runtime
        spec = a.lab_contract.get(BAL, {})
        if (
            a.dataset != "lab"
            or spec.get("kind") != "read"
            or spec.get("principal") != "bank"
            or spec.get("app") != "bank"
            or spec.get("fresh_class") != "slow"
            or spec.get("reads") != ["bank/balance/{account}"]
            or not a.tokens.get("bank")
            or not a.subject_of(BAL)
            or rt._authorized_until.get("bank", 0) <= rt.clock()
        ):
            return None
        return (
            id(a),
            a.scope,
            a.scope_for(BAL),
            a.subject_of(BAL),
            a.tokens["bank"],
            rt.step,
            rt.turn,
            rt.clock(),
            rt.auth_epoch,
            rt.data_epoch,
            account,
        )

    def offer(self, a, q, candidates):
        self.clear()
        account = requested(q)
        if not account or len(candidates) != 1:
            return
        x = next(iter(candidates.values()))
        if x["name"] == BAL and x["arguments"] == dict(account=account):
            self.pending = self.signature(a, account)

    def dispatch(self, a, name, args, call):
        pending, ready = self.pending, self.ready
        self.clear()
        sig = (
            self.signature(a, args["account"])
            if name == BAL and set(args) == {"account"} and type(args["account"]) is str
            else None
        )
        if ready and sig and ready[0] == sig and ready[2]:
            return deepcopy(ready[1]), True
        r = call()
        if (
            sig
            and sig == pending
            and self.signature(a, args["account"]) == sig
            and isinstance(r, dict)
            and set(r) == {"account", "balance"}
            and r["account"] == args["account"]
            and type(r["balance"]) in (int, float)
        ):
            self.ready = (sig, deepcopy(r), False)
        return r, False

    def decide(self, response):
        ready = self.ready
        self.clear()
        if (
            ready
            and not ready[2]
            and response.get("calls")
            and response["calls"][0]
            == dict(name=BAL, arguments=dict(account=ready[0][-1]))
        ):
            self.ready = (*ready[:2], True)
