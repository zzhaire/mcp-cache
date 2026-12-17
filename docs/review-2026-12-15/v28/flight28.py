"""One owner for concurrent dispatches of one read operation. No completed results retained."""

from concurrent.futures import Future
from contextlib import contextmanager
from threading import RLock, get_ident
from copy import deepcopy
from unittest.mock import patch
from exp_core.access import Access
from engine28 import plan


class Flights:
    def __init__(self):
        self.lock = RLock()
        self.active = {}
        self.joins = 0

    def execute(self, key, call):
        if key is None:
            return call()
        with self.lock:
            pair = self.active.get(key)
            if pair is None:
                fut = Future()
                self.active[key] = (get_ident(), fut)
            else:
                owner, fut = pair
                if owner == get_ident():
                    raise RuntimeError("recursive dispatch of one operation")
                self.joins += 1
        if pair is not None:
            return deepcopy(fut.result())
        try:
            value = call()
            fut.set_result(deepcopy(value))
            return value
        except BaseException as failure:
            fut.set_exception(failure)
            raise
        finally:
            with self.lock:
                self.active.pop(key, None)


def identity(a, name, args, op):
    if not op:
        return
    key = plan(a, name, args, "decision")
    if key is None:
        return
    return (id(a), op, key, a.runtime.stats.get("catalog_changes", 0))


@contextmanager
def dispatch():
    flights = Flights()
    original = Access.call

    def execute(a, name, args, op):
        return flights.execute(
            identity(a, name, args, op), lambda: original(a, name, args, op)
        )

    with patch.object(Access, "call", execute):
        yield flights
    assert not flights.active
