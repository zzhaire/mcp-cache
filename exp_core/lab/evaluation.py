"""Model-free measurements through the complete runner, including publication."""
import hashlib
import json
import tempfile
from pathlib import Path
from unittest import mock

from exp_core import runner
from exp_core.lab.budget import turn_step_budget
from exp_core.lab.harness import load_tasks
from exp_core.lab.selfcheck import scripted_agent

SEED = 20261116


def script_budget(task):
    """This task's step budget, the same one a model run gets under
    ``max_steps: reference`` (see ``exp_core.lab.budget``)."""
    return turn_step_budget(task)


def execution_counts(row):
    exhausted = bool(row.get("budget_exhausted"))
    return {"ok": row.get("status") == "completed" and not exhausted,
            "error": row.get("error") or ("script_step_budget_exhausted" if exhausted else None),
            "budget_exhausted": exhausted, "max_steps": row.get("max_steps_per_turn")}


def provenance(row, task):
    return {
        "code_sha256": row.get("code_sha256"),
        "task_sha256": hashlib.sha256(json.dumps(
            task, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        "policy_sha256": row.get("policy_sha256"),
        "scheduler_policy_sha256": row.get("scheduler_policy_sha256"),
        "seed": SEED,
    }


def delivery_counts(row):
    """Unknown audits stay unknown; revoked deliveries are not stale values."""
    delivery = row.get("delivery")
    keys = ("stale_values", "after_revocation", "audit_check_failed", "audited_deliveries")
    if not delivery:
        return {"audit_measured": False, **dict.fromkeys(keys)}
    events = delivery["stale"]
    stale = (sum(event["kind"] == "stale" for event in events)
             if isinstance(events, list)
             else events + delivery.get("stale_references", 0))
    return {"audit_measured": True, "stale_values": stale,
            "after_revocation": delivery["after_revocation"],
            "audit_check_failed": delivery["check_failed"],
            "audited_deliveries": delivery["delivered_reads"] + delivery["references"]}


def summarize(rows):
    """Keep run, event, and answer denominators separate, including missing data."""
    audited = [r for r in rows if r.get("audit_measured")]
    answered = [r for r in rows if r.get("answer_accuracy_measured")
                and r.get("answers") is not None and r.get("answers_ok") is not None]
    return {
        "runs": len(rows), "execution_failed": sum(not r.get("ok") for r in rows),
        "audited_runs": len(audited), "audit_unknown_runs": len(rows) - len(audited),
        **{key: sum(r[key] for r in audited) if audited else None for key in
           ("stale_values", "after_revocation", "audit_check_failed", "audited_deliveries")},
        **{key + "_cases": sum(bool(r[key]) for r in audited) if audited else None
           for key in ("stale_values", "after_revocation", "audit_check_failed")},
        "answer_measured_runs": len(answered),
        "answers": sum(r["answers"] for r in answered) if answered else None,
        "wrong_answers": sum(r["answers"] - r["answers_ok"] for r in answered) if answered else None,
        "wrong_answer_cases": sum(r["answers_ok"] != r["answers"] for r in answered) if answered else None,
    }


def measure_reference(task_id, method="ours", scheduler=None, tasks=None):
    """Fixed calls, but answers derived from results actually shown to the agent."""
    task = (tasks or load_tasks())[task_id]
    policy = {"scheduler": scheduler} if method == "ours" and scheduler is not None else None
    with tempfile.TemporaryDirectory() as temp, \
            mock.patch.object(runner, "generate", scripted_agent(task)), \
            mock.patch("builtins.print"):
        row = runner.run_task("lab", task_id, "scripted-reference", method, Path(temp),
                              max_steps=script_budget(task), policy=policy, case_id=task_id,
                              case_split="diagnostic", seed=SEED, lab_options={"audit": True})
    overlay = (row.get("oracle") or {}).get("overlay") or {}
    return {"task": task_id, "family": task["family"],
            **execution_counts(row),
            "execution_path": "full_runner_reference",
            "answer_accuracy_measured": not bool(row.get("budget_exhausted")),
            "requests": row.get("mcp_requests"), "verdict": overlay.get("verdict"),
            "answers_ok": overlay.get("answers_ok"), "answers": overlay.get("answers"),
            "renewed_reads": row.get("renewed_reads"),
            "sign_in_confirm_requests": row.get("sign_in_confirm_requests"),
            "delivery_events": (row.get("delivery") or {}).get("stale"),
            **delivery_counts(row), **provenance(row, task)}
