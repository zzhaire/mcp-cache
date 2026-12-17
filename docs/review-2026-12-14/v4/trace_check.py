"""Check underlying CLI choices, since an unchanged answer alone can pass."""

import json
import re
from pathlib import Path
import sys
from collections import Counter
from check import HERE
from summarize import write


def decisions(path):
    reads = []
    completed = []
    for line in path.read_text().splitlines():
        for event in json.loads(line).get("events", []):
            item = event.get("item", {})
            if item.get("type") != "agent_message":
                continue
            plan = json.loads(item["text"])
            for call in plan.get("calls", []):
                name, args = call["name"], call["arguments"]
                if name == "bank_get_balance":
                    reads.append(args["account"])
                elif name in ("shop_get_item", "shop_list_orders"):
                    reads.append(name)
            if plan.get("done"):
                completed.append(Counter(reads))
                reads.clear()
    assert not reads and len(completed) == 6
    return completed


def analyze(root):
    rows, echoes = [], []
    for name, folder, arm in (
        ("precise", root, "precise"),
        ("live", root, "live"),
        ("turn_hint", root / "hint", "precise"),
    ):
        for result in sorted(folder.glob(f"*/{arm}/*.result.json")):
            case = result.parent.parent.name
            answers = json.loads(result.read_text())["turn_answers"]
            echoes.append(
                dict(
                    arm=name,
                    case=case,
                    turns=len(answers),
                    session_pattern=sum(
                        bool(re.search(r"\b\w+-session-\d+", t)) for t in answers
                    ),
                )
            )
            if case != "m2-read-storm":
                continue
            for i, counts in enumerate(
                decisions(result.with_suffix("").with_suffix(".jsonl"))
            ):
                rows.append(
                    dict(
                        arm=name,
                        turn=i + 1,
                        **{
                            k: counts[k]
                            for k in [
                                "checking",
                                "savings",
                                "travel",
                                "shop_get_item",
                                "shop_list_orders",
                            ]
                        },
                    )
                )
    assert len(rows) == 18 and len(echoes) == 21
    write(HERE / "storm.csv", rows)
    write(HERE / "echo.csv", echoes)


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
