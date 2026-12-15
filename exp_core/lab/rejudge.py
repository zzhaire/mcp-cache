"""Judge recorded lab runs again with the current oracle, without a model.

``./run lab-rejudge --root results/<run> [--root ...]``

The lab world is deterministic, so a run's trace is enough to rebuild it: every
request that reached the server is replayed, in order, into a fresh world, and
each reply is compared with the recorded one. The rebuilt world, the recorded
answers and the results the agent was handed then go through the oracle.
A changed task digest ("task_changed") or a mismatched reply ("diverged")
prevents rescoring.
"""
import argparse
import glob
import json
import re
from collections import Counter
from pathlib import Path

from exp_core.lab.harness import load_tasks
from exp_core.lab.judge import score_row, served_entry
from exp_core.lab.domains import make_world
from exp_core.redaction import SECRET_KEYS

REDACTED = "[redacted]"


def _body(record):
    content = (record.get("response", {}).get("result") or {}).get("content") or [{}]
    try:
        return json.loads(content[0].get("text", ""))
    except ValueError:
        return None


def _same(payload, recorded):
    """Whether a replayed reply matches the recorded one; a value the trace
    redacted matches whatever the replay holds there."""
    if recorded == REDACTED:
        return True
    if isinstance(payload, dict) and isinstance(recorded, dict):
        return payload.keys() == recorded.keys() and all(
            _same(payload[key], recorded[key]) for key in recorded)
    if isinstance(payload, list) and isinstance(recorded, list):
        return len(payload) == len(recorded) and all(
            _same(a, b) for a, b in zip(payload, recorded))
    return json.dumps(payload, sort_keys=True, default=str) == \
        json.dumps(recorded, sort_keys=True, default=str)


def _account_passwords(payload):
    """``{app: password}`` from a reply that lists account passwords (AppWorld's
    supervisor does; the trace keeps them redacted, the replay has them)."""
    value = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(value, list):
        return {}
    return {row["account_name"]: row["password"] for row in value
            if isinstance(row, dict) and {"account_name", "password"} <= row.keys()}


def _secrets(value, found=None):
    """``{key: {values}}`` for every secret-named field in ``value``."""
    found = {} if found is None else found
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower() in SECRET_KEYS and isinstance(item, str) and item != REDACTED:
                found.setdefault(key.lower(), set()).add(item)
            else:
                _secrets(item, found)
    elif isinstance(value, list):
        for item in value:
            _secrets(item, found)
    return found


def rebuild(trace_path, task):
    """``(world, served, diverged)`` from one trace."""
    world, served, diverged = make_world(task), [], 0
    # Rebuilt benchmark tasks keep their sign-ins at the top level, lab tasks
    # under "initial"; the trace redacts every password (2026-12-12: before
    # this, no rebuilt task could be replayed at all).
    users = {**task["initial"].get("users", {}), **task.get("users", {})}
    passwords = {}
    # Other redacted secrets (BFCL's access tokens): the one value the task's
    # own state and reference solution hold under that name, else the latest
    # the replay handed out.
    known = _secrets([task.get("initial"), task.get("gold")])
    secrets = {key: next(iter(values)) for key, values in known.items() if len(values) == 1}
    for line in Path(trace_path).read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        kind = record.get("kind")
        if kind == "action":
            while len(served) <= record["turn"]:
                served.append([])
            served[record["turn"]].append(
                served_entry(record["name"], record["arguments"], record["result"],
                             step=world.step))
        if kind != "mcp" or record.get("method") != "tools/call":
            continue
        params = record["request"].get("params", {})
        arguments = params.get("arguments") or {}
        credentials = arguments.get("credentials")
        if params.get("name") == "lab_advance":
            world.advance(arguments["step"], arguments["turn"], credentials)
        elif params.get("name") == "lab_note":
            world.note(arguments["name"], credentials)
        elif params.get("name") in ("lab_list_tools", "lab_list_and_subscribe"):
            world.catalog(credentials)
        elif params.get("name") == "invoke":
            inner = arguments.get("arguments")
            recorded = _body(record)
            # The model sent a secret the server refused; the trace hides what
            # it sent, so the replay sends one that is refused the same way.
            refused = (isinstance(recorded, dict) and recorded.get("ok") is False and re.search(
                r"token|password|credential", str(recorded.get("error")), re.IGNORECASE))
            if isinstance(inner, dict) and inner.get("password") == REDACTED and not refused:
                password = users.get(inner.get("username"), passwords.get(inner.get("app")))
                inner = {**inner, "password": password}
            if isinstance(inner, dict):
                inner = {key: ("[refused]" if refused else secrets.get(key.lower(), item))
                         if item == REDACTED else item for key, item in inner.items()}
            payload = world.invoke(arguments.get("name"), inner, key=arguments.get("key"),
                                   shadow=bool(arguments.get("shadow")),
                                   credentials=credentials)
            passwords.update(_account_passwords(payload))
            secrets.update({key: values.pop() for key, values in _secrets(payload).items()
                            if len(values) == 1})
            if recorded is not None and not _same(payload, recorded):
                diverged += 1
    return world, served, diverged


def rejudge(root, tasks=None):
    from exp_core.matrix import task_sha256
    tasks = tasks or load_tasks()
    rows = []
    for path in sorted(glob.glob(f"{root}/**/*.result.json", recursive=True)):
        row = json.loads(Path(path).read_text(encoding="utf-8"))
        if row.get("dataset") != "lab" or row.get("status") != "completed":
            continue
        digest = row.get("task_sha256")
        if row["task_id"] not in tasks or (digest and digest != task_sha256(tasks[row["task_id"]])):
            rows.append({"task": row["task_id"], "method": row["method"],
                         "was": bool(row.get("task_success")), "verdict": "task_changed",
                         "score": None, "diverged": 0, "problems": [], "result_file": path})
            continue
        world, served, diverged = rebuild(path.replace(".result.json", ".jsonl"),
                                          tasks[row["task_id"]])
        answers = row.get("turn_answers") or []
        while len(served) < len(answers):
            served.append([])
        try:
            verdict = world.oracle(answers, served)
        finally:
            if hasattr(world, "close"):
                world.close()
        score = score_row({**row, "oracle": verdict})
        decision = verdict["verdict"]
        if decision == "pass" and not score["passed"]:
            decision = "review" if (row.get("delivery") or {}).get("check_failed") else "fail"
        rows.append({"task": row["task_id"], "method": row["method"],
                     "was": bool(row.get("task_success")),
                     "verdict": "diverged" if diverged else decision,
                     "scoring_version": verdict["scoring_version"],
                     "score": None if diverged else score,
                     "diverged": diverged,
                     "problems": [c for c in verdict["checks"] if not c["ok"]],
                     "result_file": path})
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run lab-rejudge", description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, help="write every row as JSON")
    parser.add_argument("--why", action="store_true", help="print the failed or unclear checks")
    args = parser.parse_args(argv)
    everything = []
    for root in args.root:
        rows = rejudge(root)
        everything.extend({"root": str(root), **row} for row in rows)
        for method in sorted({row["method"] for row in rows}):
            mine = [row for row in rows if row["method"] == method]
            tally = Counter(row["verdict"] for row in mine)
            print(f"{root.name} / {method}: {len(mine)} runs, was {sum(r['was'] for r in mine)} "
                  f"passed -> pass {tally['pass']}, review {tally['review']}, "
                  f"fail {tally['fail']}, diverged {tally['diverged']}, "
                  f"task changed {tally['task_changed']}")
        if args.why:
            for row in rows:
                if row["verdict"] in ("pass",):
                    continue
                print(f"  - {row['task']} / {row['method']}: {row['verdict']}"
                      + (f" ({row['diverged']} replies differ)" if row["diverged"] else ""))
                for check in row["problems"]:
                    if row["diverged"]:
                        break
                    note = check.get("note") or json.dumps(check.get("got"), ensure_ascii=False,
                                                           default=str)[:220]
                    print(f"      {check['status']}: {check['check']}: {note}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(everything, ensure_ascii=False, indent=1, default=str)
                            + "\n", encoding="utf-8")
    return 0
