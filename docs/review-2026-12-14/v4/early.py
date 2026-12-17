"""Replay the two prototype selectors with the current host and validation schema."""

import sys
from pathlib import Path
from unittest.mock import patch

import check
import initial_gate
from ours import client_reuse

if __name__ == "__main__":
    part, mode, destination = sys.argv[1:]
    assert mode in ("live", "adaptive", "explicit")
    policy = check.client_policy("live" if mode == "live" else "precise")

    def select(history, question, ignored, *args):
        return initial_gate.eligible_history(history, question, mode, *args)

    with (
        patch.object(check, "client_policy", return_value=policy),
        patch.object(client_reuse, "eligible_history", select),
    ):
        check.run(part, mode, Path(destination))
