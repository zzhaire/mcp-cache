"""Run all v19 regressions with the new local guard."""

import final19, collection_edges, sys
from guard import logged_out
from pathlib import Path

if __name__ == "__main__":
    out = Path(sys.argv[2]) / "guard"
    with logged_out():
        if sys.argv[1] == "collections":
            collection_edges.test("final", out)
        else:
            final19.main(sys.argv[1], out)
