from pathlib import Path
from unittest.mock import patch
import sys
import runner22, play22, shock22
from physical23 import Stage


def run(mode, part, out):
    out.mkdir(exist_ok=True, parents=True)
    with patch.object(runner22, "Stage", Stage):
        if part == "play":
            # Keep the original labels and fixed expectations, including both later cases.
            with patch.object(
                play22, "OPTIONS", play22.OPTIONS + ("end_point", "end_repeat")
            ):
                return play22.run(mode, out)
        if part == "shock":
            return shock22.run(mode, out)
        return runner22.run(mode, part, out)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
