"""A model-free estimate of what a scheduler policy costs on a lab task.

The real runner and the real lab server are driven by a scripted agent that
*trusts the host*: it follows the task's reference solution, but

- a read whose value the runtime block already gives it (or that is still in
  its own, uncompacted conversation) is not called again;
- a list that was only looked up to resolve names is not read when every value
  the question asks for is already at hand;
- a turn with no write, whose asked values are all at hand, is answered at
  once, without signing in or reading anything.

This is what real models were seen to do when the block held the answer
(docs/smoke-v4-report.md: they skip the whole sign-in -> list -> read chain).
The estimate is an upper bound on what the block can save: a real model does
not always trust it. It is used to rank candidate policies before real runs
(``ours/autotune.py``), never as a result.

Reported per run: ``rounds`` (model decisions), ``requests`` (to the server,
catalog included), ``context_bytes`` (sum of the prompt sizes: the token
proxy), ``stale`` (values the audit found outdated), ``ok`` (run completed).
"""
import copy
import glob
import json
import tempfile
from pathlib import Path
from unittest import mock

from data.lab_expect import BARE
from exp_core import runner
from exp_core.lab.domains import make_world
from exp_core.lab.harness import TurnScript, load_tasks, run_gold

PREFIX = "'shown_earlier' means the result is in this conversation and still current:\n"
SEED = 20261116


def _key(name, arguments):
    return (name, json.dumps(arguments, sort_keys=True))


def block_items(context):
    """Reads whose values the latest runtime block gives: ``{(name, args)}``."""
    start = context.index("Conversation:\n") + len("Conversation:\n")
    messages, _ = json.JSONDecoder().raw_decode(context[start:])
    runtime = [m for m in messages if m["role"] == "runtime"]
    if not runtime or PREFIX not in runtime[-1]["content"]:
        return set(), messages
    text = runtime[-1]["content"]
    try:
        items, _ = json.JSONDecoder().raw_decode(text[text.index(PREFIX) + len(PREFIX):])
    except ValueError:
        return set(), messages
    return {_key(item["call"], item["arguments"]) for item in items}, messages


def trusting_agent(task, answers, counters):
    contract = make_world(task).contract()
    agents = task.get("agents")
    compact = task.get("context") == "answers_only"
    kind = lambda call: contract.get(call["name"], {}).get("kind")  # noqa: E731
    state = {"turn": 0, "script": None, "pending": None, "emitted": None, "logins": {},
             "own": {}}

    def pure_reads(calls):
        return bool(calls) and all(kind(c) == "read" for c in calls)

    def generate(model, context, trace, *args, **kwargs):
        covered, messages = block_items(context)
        counters["rounds"] += 1
        counters["context_bytes"] += len(context.encode())
        turn = task["gold"][state["turn"]]
        speaker = agents[state["turn"]] if agents else None
        own = set() if compact else state["own"].setdefault(speaker, set())
        if state["script"] is None:
            state["script"] = TurnScript(turn, contract, state["logins"])
        elif state["pending"] is not None:
            shown = [json.loads(m["content"]).get("result") for m in messages
                     if m["role"] == "tool"]
            emitted = state["emitted"]
            got = iter(shown[len(shown) - len(emitted):] if emitted else [])
            results = [next(got) if call in emitted else None for call in state["pending"]]
            state["script"].record(state["pending"], results)
        at_hand = covered | own
        steps = [calls for calls, _ in state["script"].queue]
        read_steps = [calls for calls in steps if pure_reads(calls)]
        final = read_steps[-1] if read_steps else None
        final_at_hand = final is not None and all(
            _key(c["name"], c["arguments"]) in at_hand for c in final)
        writes_left = any(kind(c) == "write" for calls in steps for c in calls)
        while True:
            calls = state["script"].next_calls()
            if calls is None:
                answer = answers[state["turn"]]
                state.update(turn=state["turn"] + 1, script=None, pending=None, emitted=None)
                return {"calls": [], "done": True, "answer": answer}, {}
            if not calls:
                state["script"].record(calls, [])
                continue
            if final_at_hand and not writes_left:
                # Everything asked for is at hand: nothing to sign in for or look up.
                state["script"].record(calls, [None] * len(calls))
                continue
            if pure_reads(calls):
                missing = [c for c in calls
                           if _key(c["name"], c["arguments"]) not in at_hand]
                lookup_only = calls is not final and final_at_hand
                if not missing or lookup_only:
                    state["script"].record(calls, [None] * len(calls))
                    continue
                emit = missing
            else:
                emit = calls
            if any(kind(c) == "write" for c in emit):
                for seen in state["own"].values():
                    seen.clear()  # a write: what this agent remembers may be outdated
            for c in emit:
                if kind(c) == "read" and not compact:
                    state["own"].setdefault(speaker, set()).add(_key(c["name"], c["arguments"]))
            state["pending"], state["emitted"] = calls, emit
            return {"calls": [{"name": c["name"], "arguments": c["arguments"]} for c in emit],
                    "done": False, "answer": ""}, {}
    return generate


_ANSWERS = {}


def reference_answers(task):
    if task["id"] not in _ANSWERS:
        _ANSWERS[task["id"]] = run_gold(copy.deepcopy(task), BARE)["answers"]
    return _ANSWERS[task["id"]]


def measure(task_id, method="ours", scheduler=None, tasks=None):
    """One simulated run. ``scheduler``: a preset name or a policy dict (ours only)."""
    task = (tasks or load_tasks())[task_id]
    counters = {"rounds": 0, "context_bytes": 0}
    agent = trusting_agent(task, reference_answers(task), counters)
    policy = {"scheduler": scheduler} if (method == "ours" and scheduler is not None) else None
    with tempfile.TemporaryDirectory() as temp, \
            mock.patch.object(runner, "generate", agent), mock.patch("builtins.print"):
        runner.run_task("lab", task_id, "simulated", method, Path(temp), max_steps=16,
                        policy=policy, case_id=task_id, case_split="dev", seed=SEED,
                        lab_options={"audit": True})
        row = json.loads(Path(glob.glob(f"{temp}/*.result.json")[0]).read_text())
    delivery = row.get("delivery") or {}
    overlay = (row.get("oracle") or {}).get("overlay") or {}
    return {"task": task_id, "family": task["family"], "ok": row.get("status") == "completed",
            "error": row.get("error"),
            "rounds": counters["rounds"], "requests": row.get("mcp_requests") or 0,
            "context_bytes": counters["context_bytes"],
            "stale": len(delivery.get("stale") or []),
            "after_revocation": delivery.get("after_revocation", 0),
            "answers_ok": overlay.get("answers_ok"), "answers": overlay.get("answers"),
            "prefetch": row.get("prefetch_requests") or 0}


def _job(args):
    task_id, method, scheduler = args
    try:
        return measure(task_id, method, scheduler)
    except Exception as error:  # noqa: BLE001
        return {"task": task_id, "ok": False, "error": repr(error)[:300]}


def measure_many(task_ids, method="ours", scheduler=None, workers=8):
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_job, [(t, method, scheduler) for t in task_ids]))


if __name__ == "__main__":
    import sys
    ids = sys.argv[1:] or ["lab-team-relay-0"]
    for label, method, scheduler in (("bare", "bare", None), ("strong", "strong", None),
                                     ("default", "ours", "default"),
                                     ("unified", "ours", "unified"),
                                     ("unified_recheck", "ours", "unified_recheck")):
        for row in measure_many(ids, method, scheduler):
            print(label, json.dumps(row, ensure_ascii=False))
