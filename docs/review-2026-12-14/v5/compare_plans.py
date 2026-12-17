"""Separate aggregate-query experiment. Never change the fixed replay scores."""

import csv
from unittest.mock import patch

import os
from pathlib import Path
from study import HERE, config, check
from collection_plan import PlannedReader

OUTPUT = Path(os.getenv("REPLAY_OUTPUT", HERE))


def run(case, task, enabled):
    def agent(t):
        nonlocal reader
        reader = PlannedReader(check.agent(t), enabled)
        return reader

    reader = None
    with (
        patch.object(check.comp, "scripted_agent", agent),
        patch.object(
            check.comp.runner.MCP,
            "tool",
            check.guarded_call(check.comp.runner.MCP.tool),
        ),
    ):
        result = check.comp.measure(
            "receipts", "smoke-v6", case, task, config("receipts")
        )
    assert not result["notifications"] and not result["header_checks"]
    return result, reader


if __name__ == "__main__":
    rows = []
    for suite, case, task in check.cases("transfer"):
        if task["domain"] != "appworld" or "spotify" not in task["apps"]:
            continue
        ref, base = run(case, task, False)
        data, alt = run(case, task, True)
        r = dict(
            case=case,
            base=ref["requests"],
            planned=data["requests"],
            pages=alt.batches.count("pages"),
            albums=alt.batches.count("album"),
            fallbacks=alt.fallbacks,
            fields_equal=int(base.samples == alt.samples),
            compared=len(base.samples),
            base_pass=ref["passed"],
            planned_pass=data["passed"],
            stale=data["stale_values"],
            revoked=data["after_revocation"],
            code=data["code_sha256"],
        )
        print(list(r.values())[:-1], flush=True)
        if base.samples != alt.samples:
            print(
                [
                    i
                    for i, (a, b) in enumerate(zip(base.samples, alt.samples))
                    if a != b
                ][:30]
            )
        rows.append(r)
    assert len(rows) == 3
    with (OUTPUT / "plans.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
