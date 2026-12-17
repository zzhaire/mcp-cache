"""Controlled replay, same ordinary MCP interface as v4."""

from pathlib import Path
import json
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v4"))
import check
import pilot


def config(arm):
    if arm == "previous":
        return json.loads(Path("configs/experiments/client-reuse.json").read_text())
    policy = json.loads(Path("configs/experiments/client-receipts.json").read_text())
    ov = policy["scheduler"]["overrides"]
    if arm == "demand":
        ov["prefetch"] = {"enabled": False}
    elif arm != "receipts":
        raise ValueError(arm)
    return policy


if __name__ == "__main__":
    part, arm, out = sys.argv[1:]
    with patch.object(check, "client_policy", config):
        if part.isdigit():
            with (
                patch.object(check.comp, "policy_for", config),
                patch.object(
                    check.comp.runner.MCP,
                    "tool",
                    check.guarded_call(check.comp.runner.MCP.tool),
                ),
            ):
                pilot.run(Path(out), arm, int(part))
        else:
            check.run(part, arm, Path(out))
