"""All 30 stress scenarios in the local MCP runner with a scripted agent.
No LLM. The script follows reference actions and ignores extra context.
"""
import csv
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from exp_core import runner
from exp_core.lab.evaluation import delivery_counts, execution_counts, provenance, script_budget, SEED
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent


ARMS = ("bare", "strong", "ours", "unified_confirm")


def measure(task, arm):
    method = "ours" if arm == "unified_confirm" else arm
    preset = "unified_team" if arm == "ours" else arm
    policy = {"scheduler": preset} if method == "ours" else None
    with tempfile.TemporaryDirectory() as temp, \
            mock.patch.object(runner, "generate", scripted_agent(task)), \
            mock.patch("builtins.print"):
        row = runner.run_task("lab", task["id"], "scripted-reference", method, Path(temp),
                              max_steps=script_budget(task), policy=policy, case_id=task["id"],
                              case_split="diagnostic", seed=SEED,
                              lab_options={"audit": True, "reuse_hint": arm != "bare"})
    events = (row.get("delivery") or {}).get("stale") or []
    return dict(arm=arm, task=task["id"], **execution_counts(row),
                verdict=(row.get("oracle") or {}).get("verdict"), R=row.get("mcp_requests"),
                **delivery_counts(row), **provenance(row, task),
                events=" | ".join("/".join([e["where"], e["kind"], e["tool"]]) for e in events))


def main():
    tasks = load_tasks()
    cases = json.loads(Path("data/lab-stress-cases.json").read_text())["cases"]
    rows = [measure(tasks[c["task_id"]], arm) for c in cases for arm in ARMS]
    with (HERE / "runner.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for arm in ARMS:
        group = [r for r in rows if r["arm"] == arm]
        print(arm, len(group), sum(r["verdict"]=="pass" for r in group),
              {k:sum(r[k] or 0 for r in group) for k in ("R", "stale_values","after_revocation",
                                                          "audit_check_failed","audited_deliveries")})
        for r in group:
            if not r["ok"] or not r["audit_measured"] or r["events"] or r["verdict"]!="pass":
                print(r["task"], r["ok"], r["verdict"], r["events"])


if __name__ == "__main__":
    main()
