from pathlib import Path
from unittest.mock import patch
import sys, twin25, pressure24
from route27 import Plan, Memory
from trial16 import write


def staging(out, modes):
    rows = []
    with (
        patch.object(pressure24, "Stage", Plan),
        patch.object(pressure24, "Roster", Memory),
    ):
        for suite, k, t in twin25.check.cases("extra"):
            if t.get("parallel"):
                continue
            for m in modes:
                r, c = pressure24.attempt(t, m)
                rows.append(
                    dict(
                        case=k,
                        mode=m,
                        requests=r["requests"],
                        cover=c["cover"],
                        bank=c["bound_rosters"],
                        shop=c["direct"],
                    )
                )
    write(out / "staging.csv", rows)
    with patch.object(twin25, "Router", Plan), patch.object(twin25, "Session", Memory):
        twin25.scan(out, modes)


if __name__ == "__main__":
    staging(Path(sys.argv[1]), sys.argv[2:])
