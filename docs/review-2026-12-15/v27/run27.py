"""Use the existing isolated test adapter. Per-batch logs contain no messages, values or tokens."""

from unittest.mock import patch
from pathlib import Path
from trial16 import write
from route27 import Memory, Plan
from binding27 import binding
from contextlib import nullcontext
import run26, sys


def run(mode, part, out):
    trace = []
    measure = run26.runner22.check.comp.measure

    def observe(arm, s, k, t, path):
        start = len(trace)
        r = measure(arm, s, k, t, path)
        for entry in trace[start:]:
            entry["case"] = k
        return r

    class Watch(Plan):
        def before(self, calls, a):
            def log(method, n):
                trace.append(
                    dict(
                        mode=mode,
                        part=part,
                        case="",
                        route=method,
                        proposed=len(calls),
                        planned=n,
                    )
                )

            self.tally = log
            return super().before(calls, a)

    with (
        binding() if mode == "verified" else nullcontext(),
        patch.object(run26, "Router", Watch),
        patch.object(run26, "Session", Memory),
        patch.object(run26.runner22.check.comp, "measure", observe),
    ):
        if part == "profile":
            import profile27

            with run26.planner(mode):
                profile27.run(mode, out)
        elif part == "payment":
            import payment27

            with run26.planner(mode):
                payment27.run(mode, out)
        elif part == "triad":
            import switch27

            with run26.planner(mode):
                switch27.run(mode, out)
        else:
            run26.run(mode, part, out)
    write(out / f"{mode}-{part}-routes.csv", trace)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
