"""Replay paired state changes through a local MCP server without a model API."""

import argparse
import csv
import hashlib
import json
import os
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from runtime import HERE, LOCK, PAIRS, ROOT, check, digest, policy, prepare, variant


def scripted(plan):
    positions = Counter()

    def generate(model, context, trace, *args, lab_turn=None, **kwargs):
        calls = plan["script"][lab_turn]
        index = positions[lab_turn]
        positions[lab_turn] += 1
        if index < len(calls):
            return dict(calls=[calls[index]], done=False, answer=""), {}
        return dict(calls=[], done=True, answer="Trace complete."), {}

    generate.accepts_lab_turn = True
    return generate


def audit(plan, row, folder):
    """Match the final read to its wire request and the evaluator's shadow result."""
    task = plan["task"]["id"]
    check(row["status"] == "completed", row.get("traceback") or task)
    check(
        not row["delivery"]["check_failed"] and not row.get("budget_exhausted", False),
        task,
    )
    trace = (folder / (row["run_id"] + ".jsonl")).read_text().splitlines()
    events = [json.loads(line) for line in trace]
    actions = [i for i, event in enumerate(events) if event["kind"] == "action"]
    names = [call["name"] for turn in plan["script"] for call in turn]
    check([events[i]["name"] for i in actions] == names, task)
    target = plan["target"]
    first, last = (row["read_observation"]["events"][i] for i in (0, -1))
    check(first["server_requests"] and not first["failed"], task)
    check(last["tool"] == target["name"] and last["turn"] == 1, task)
    wire, shadow = [], []
    for event in events[actions[-2] + 1 :]:
        if event["kind"] != "mcp":
            continue
        params = event["request"].get("params", {})
        if params.get("name") != "invoke":
            continue
        args = params["arguments"]
        if args["name"] != target["name"] or args["arguments"] != target["arguments"]:
            continue
        reply = json.loads(event["response"]["result"]["content"][0]["text"])
        if not event["control"]:
            wire.append(reply)
        elif args.get("shadow"):
            shadow.append(reply)
    remote = bool(wire)
    local = bool(last["m2_hit"])
    denied = bool(last["failed"])
    check(remote == bool(last["server_requests"]) and remote != local, task)
    answer = events[actions[-1]]["result"]
    if denied:
        check(
            remote
            and not wire[-1]["ok"]
            and wire[-1]["error_code"] in ("unauthorized", "business_error"),
            task,
        )
        bad = False
    else:
        check(bool(shadow), task)
        if remote:
            check(wire[-1]["ok"] and wire[-1]["value"] == answer, task)
        bad = not shadow[-1]["ok"] or answer != shadow[-1]["value"]
    check(bad == bool(row["delivery"]["stale"]), task)
    if plan["branch"] == "A":
        return local and not bad and not denied
    return remote and not bad and (not denied or plan["expected"] == "deny_or_reauthenticate")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=PAIRS, default="Ours")
    parser.add_argument("--pairs", type=int, default=50, choices=range(1, 51), metavar="1..50")
    args = parser.parse_args()
    manifest = HERE / "state_pairs.json"
    check(digest(manifest) == LOCK["state_pairs"], "State-pair manifest changed")
    plans = json.loads(manifest.read_text())
    selected = {p["pair"] for p in plans[: args.pairs]}
    os.environ.update(
        MCP_EXPERIMENT_ENV=os.devnull,
        HF_HUB_OFFLINE="1",
        TOKENIZERS_PARALLELISM="false",
        OMP_NUM_THREADS="1",
    )
    with tempfile.TemporaryDirectory() as tmp:
        runner = prepare(tmp, variant("pairs", args.arm))
        method, config = policy(runner, args.arm)
        (Path("data") / "lab-tasks.json").write_text(json.dumps([p["task"] for p in plans]))
        # These additional tool/query embeddings are only for the scripted workload.
        if args.arm == "Ours":
            import numpy as np
            from ours.catalog_render import cache

            extra = HERE / "state_vectors.npz"
            check(digest(extra) == LOCK["state_vectors"], "State vectors changed")
            with np.load(extra, allow_pickle=False) as vectors:
                check(cache().keys().isdisjoint(vectors.files), "Duplicate vector key")
                cache().update(dict(vectors))
        verdicts = {}
        for plan in plans:
            if plan["pair"] not in selected:
                continue
            task = plan["task"]["id"]
            folder = Path(tmp) / task
            folder.mkdir()
            fingerprint = hashlib.sha256(json.dumps(plan["task"], sort_keys=True).encode())
            with patch.object(runner, "generate", scripted(plan)):
                row = runner.run_task(
                    "lab",
                    task,
                    "scripted-host-replay",
                    method,
                    folder,
                    policy=config,
                    case_id=task,
                    case_split="dev",
                    scenario=plan["kind"],
                    lab_options=dict(
                        audit=True, observe_reads=True, reuse_hint=args.arm != "Ours"
                    ),
                    max_steps=36,
                    seed=20261116,
                    delay_ms=0,
                    jitter_ms=0,
                    suite_sha256=LOCK["state_pairs"],
                    task_sha256=fingerprint.hexdigest(),
                )
            verdicts[task] = audit(plan, row, folder)
        with (ROOT / "evidence/state.csv").open() as handle:
            expected = {
                x["case"]: bool(int(x["correct_path"]))
                for x in csv.DictReader(handle)
                if x["arm"] == args.arm and x["pair"] in selected
            }
        check(len(verdicts) == len(selected) * 2, "Incomplete replay")
        passed = sum(verdicts[k + "-A"] and verdicts[k + "-B"] for k in selected)
        print(f"{args.arm}: {passed}/{len(selected)} pairs passed")
        check(verdicts == expected, "Branch outcomes differ from the archived run")


if __name__ == "__main__":
    main()
