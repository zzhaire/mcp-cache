"""Run one Claude trajectory: ROOT {precise,live} CASE_INDEX (0 through 6)."""

import sys
from pathlib import Path
from unittest.mock import patch

import check
import pilot

ARMS = ("precise", "live")


def run(root, arm, i):
    assert arm in ARMS
    with (
        patch.object(check.comp, "policy_for", check.client_policy),
        patch.object(
            check.comp.runner.MCP,
            "tool",
            check.guarded_call(check.comp.runner.MCP.tool),
        ),
    ):
        pilot.run(root, arm, i)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
