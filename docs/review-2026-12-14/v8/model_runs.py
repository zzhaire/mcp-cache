"""Run one opt-in, isolated Claude CLI trajectory on existing dev data."""

import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v5"))
from study import check, pilot, config

CASES = (*pilot.CASES, "lab-team-relay-0", "recon-appworld-c901732_2-catalog")
ARMS = (
    "receipts",
    "plan",
    "direct",
    "ledger",
    "session",
    "page",
    "focus",
    "group",
    "route",
)


def run(output, arm, i):
    if arm not in ARMS:
        raise ValueError(arm)
    original = pilot.runner.generate

    def generate(model, context, trace, **kwargs):
        if arm == "route":
            from route import routed

            context = routed(context)
        elif arm == "group":
            from group_plan import prepare_group

            context = prepare_group(context)
        elif arm == "focus":
            from focus import focused

            context = focused(context)
        elif arm != "receipts":
            from planning import prepare

            context = prepare(context, arm)
        return original(model, context, trace, **kwargs)

    with (
        patch.object(pilot, "CASES", CASES),
        patch.object(check.comp, "policy_for", lambda _: config("receipts")),
        patch.object(pilot.runner, "generate", generate),
        patch.object(
            pilot.runner.MCP, "tool", check.guarded_call(pilot.runner.MCP.tool)
        ),
    ):
        pilot.run(output, arm, i)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
