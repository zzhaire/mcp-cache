"""Isolated original runner. No planner access to future operations or scoring state."""

from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
import sys
import runner22, shock22
from plan24 import Plan, Equality, install_results


@contextmanager
def planner(mode):
    from fan24 import Fan, Flight
    from branch24 import Branch

    fan = mode in ("flight", "products")
    acc = runner22.local.Access
    dispatch = acc.call

    def flush(a, *args, **kwargs):
        if hasattr(a, "_flight24"):
            a._flight24.clear()
        return dispatch(a, *args, **kwargs)

    ts = runner22.local.TurnScript
    original = ts.record

    def save(s, calls, values):
        original(s, calls, values)
        install_results(s)

    with (
        patch.object(acc, "call", flush),
        patch.object(ts, "record", save),
        patch.object(runner22, "Roster", Flight if fan else Equality),
        patch.object(
            runner22, "Stage", Fan if fan else Branch if mode == "branch" else Plan
        ),
    ):
        yield


def run(mode, part, out):
    with planner(mode):
        if part == "cross":
            import cross24

            return cross24.run(mode, out)
        if part == "shock":
            return shock22.run(mode, out)
        return runner22.run(mode, part, out)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
