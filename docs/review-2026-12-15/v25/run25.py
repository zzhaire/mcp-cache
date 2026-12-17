from pathlib import Path
from unittest.mock import patch
from contextlib import contextmanager
import sys
import runner22, shock22
from plan24 import install_results
from adaptive25 import Router, Session


@contextmanager
def planner():
    ts = runner22.local.TurnScript
    original = ts.record

    def save(s, calls, values):
        original(s, calls, values)
        install_results(s)

    with (
        patch.object(ts, "record", save),
        patch.object(runner22, "Roster", Session),
        patch.object(runner22, "Stage", Router),
    ):
        yield


def run(mode, part, out):
    with planner():
        if part == "rotate":
            import rotate25

            return rotate25.run(mode, out)
        if part == "reports":
            import stress25

            return stress25.run(mode, out)
        if part == "cross":
            import cross24

            return cross24.run(mode, out)
        if part == "shock":
            return shock22.run(mode, out)
        return runner22.run(mode, part, out)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
