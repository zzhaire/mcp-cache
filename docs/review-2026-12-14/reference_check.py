"""Offline scripted access-path checks. These are NOT LLM task runs."""
import csv
import json
import sys
from pathlib import Path
from collections import Counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from exp_core.lab.harness import load_tasks, run_gold
from exp_core.runner import resolve_policy


def main():
    tasks, rows = load_tasks(), []
    for suite in ("lab-stress", "smoke-v6"):
        cases = json.loads(Path(f"data/{suite}-cases.json").read_text())["cases"]
        for arm, contract in (("bare", "full"), ("strong", "full"), ("ours", "full"),
                              ("ours", "annotations"), ("ours", "wrong")):
            if suite == "smoke-v6" and contract != "full":
                continue
            policy = resolve_policy(arm, {"scheduler": "unified_team"} if arm == "ours" else None)
            group = []
            for case in cases:
                task = tasks[case["task_id"]]
                result = run_gold(task, policy, seed=20261116, listing="per_turn",
                                  contract_level=contract, shadow_verify=False)
                group.append(dict(suite=suite, arm=arm, contract=contract, task=task["id"],
                                  verdict=result["oracle"]["verdict"], R=result["requests"],
                                  **result["delivery"]))
            print(suite, arm, contract, Counter(r["verdict"] for r in group),
                  {k:sum(r[k] for r in group) for k in ["R","stale","after_revocation","check_failed"]},
                  flush=True)
            rows.extend(group)
    with (HERE / "reference.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
