"""Plan one simultaneous bank observation for already waiting consumers.

The caller supplies the live authorization binding and controls admission to a
closed, unordered round. No values, credentials or keys survive on this planner.
The default is an independent physical read for every request.
"""

from dataclasses import dataclass, field
from typing import Hashable


@dataclass(frozen=True)
class Binding:
    host: str
    task: Hashable
    subject: str
    session_generation: Hashable = field(repr=False)
    scope: str = "bank"

    def known(self):
        return (
            all((self.host, self.subject, self.scope, self.session_generation))
            and self.task is not None
        )


@dataclass(frozen=True)
class Demand:
    reader: Hashable
    account: str
    binding: Binding
    joint: bool = False


def group(demands):
    """Map each physical read to the positions sharing its observation.

    Only one request per reader/account may participate. Any repeat from one
    reader might be an ordered re-read. Leave the whole round intact then.
    Never admit work after dispatch, even if the first call is still running.
    """
    batch = tuple(demands)
    keys = set()
    groups = {}
    for idx, d in enumerate(batch):
        identity = (d.reader, d.account, d.binding)
        if (
            not d.joint
            or d.reader is None
            or not d.binding.known()
            or not isinstance(d.account, str)
            or not d.account
            or identity in keys
        ):
            return tuple((i,) for i in range(len(batch)))
        keys.add(identity)
        groups.setdefault((d.binding, d.account), []).append(idx)
    return tuple(tuple(v) for v in groups.values())


def read_round(demands, live_binding, fetch, deliver):
    """Synchronous, serialized dispatch. Every seat is granted before fetch.

    The host checks the binding per reader, fetches via normal authorization,
    then atomically commits a result to that closed group via deliver. A changed
    binding or a failure must not be satisfied with an earlier answer. Exceptions
    propagate to the caller. No automatic retargeting to another identity.
    """
    batch = tuple(demands)
    for seats in group(batch):
        first = batch[seats[0]]
        if not first.binding.known():
            raise PermissionError("missing bank binding")

        def check():
            for i in seats:
                if live_binding(batch[i].reader) != first.binding:
                    raise PermissionError("bank binding changed")

        check()
        value = fetch(first)
        check()
        if not valid_balance(first.account, value):
            raise ValueError("no current balance returned")
        deliver(seats, value["balance"])


def valid_balance(account, value):
    return (
        isinstance(value, dict)
        and value.get("account") == account
        and type(value.get("balance")) in (int, float)
        and "error" not in value
    )
