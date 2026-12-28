"""Evaluate new C1 traces with the reviewed item rubric. Does not call a model."""

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from scoring import aliases, base, supplement
from scoring.headers import header

from runtime import LOCK, ROOT, check, variant


def missing_items(result, credited):
    missing = defaultdict(list)
    for item in base.checks(result):
        if item["status"] == "ok" or item["check"] in credited:
            continue
        match = re.match(r"answer turn (\d+) (.*)", item["check"])
        if match:
            missing[int(match[1])].append((match[2], item["want"]))
    return missing


def context(actions, turn):
    names = defaultdict(set)
    submitted = []
    for event in actions:
        value = event["result"]
        if event["turn"] > turn or not isinstance(value, dict):
            continue
        for identifier, name in (
            ("plan_id", "name"),
            ("device_id", "model"),
            ("song_id", "title"),
        ):
            if value.get(name) and value.get(identifier) is not None:
                names[str(value[identifier])].add(str(value[name]).lower())
        if (
            event["turn"] == turn
            and event["name"] == "supervisor__complete_task"
            and event["arguments"].get("answer")
            and "message" in value
            and "error" not in value
        ):
            submitted.append(event["arguments"]["answer"])
    unique = {key: next(iter(values)) for key, values in names.items() if len(values) == 1}
    return unique, submitted[0] if len(submitted) == 1 else ""


def score(path, result, prompts, denominator, suite):
    if result.get("usage_unknown_attempts"):
        raise ValueError("Missing usage, review this run before aggregation")
    if result["status"] != "completed":
        failure = str(result.get("error", "")).lower()
        malformed = 'name, arguments = call["name"], call["arguments"]' in (
            result.get("traceback") or ""
        )
        check(
            malformed
            or any(
                reason in failure
                for reason in (
                    "structured final output",
                    "context length",
                    "maximum context",
                    "context window",
                    "too many tokens",
                )
            ),
            "Infrastructure error: review the run before grading",
        )
        return 0, denominator
    credited = set()
    case = result["task_id"]
    count, asked = base.evaluate(path, result, [] if "tau2-" in case else prompts, credited)
    check(asked == denominator, f"Item count drift for {case}")
    missing = missing_items(result, credited)
    if missing:
        trace = path.with_name(result["run_id"] + ".jsonl")
        with trace.open() as handle:
            actions = [event for event in map(json.loads, handle) if event["kind"] == "action"]
        for turn, items in missing.items():
            names, submitted = context(actions, turn)
            text = result["turn_answers"][turn].strip() or submitted
            additional = {key for key, _ in aliases.extra(text, names, prompts[turn], items)}
            additional.update(supplement.extra(text, prompts[turn], items))
            if suite == "ablation":
                additional.update(supplement.extra(header(text), prompts[turn], items))
            count += len(additional)
    check(0 <= count <= asked, f"Invalid item count for {case}")
    return count, asked


def load_prompts(data):
    turns = {}
    for path in data.glob("recon-*-tasks.json"):
        for item in json.loads(path.read_text()):
            turns[item["id"]] = item["turns"]
    return turns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("main", "ablation", "stress"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--data", type=Path, default=ROOT / "runtime/data")
    args = parser.parse_args()
    protocol = json.loads((args.folder / "protocol.json").read_text())
    arm = protocol["arm"]
    with (ROOT / "evidence" / (args.suite + ".csv")).open() as f:
        sizes = {r["case"]: int(r["asked"]) for r in csv.DictReader(f) if r["arm"] == arm}
    prompts = {} if args.suite == "stress" else load_prompts(args.data)
    output = csv.writer(sys.stdout)
    output.writerow(
        ["case", "arm", "inputs", "outputs", "total", "remote", "correct", "asked"]
    )
    files = sorted(args.folder.glob("*/*.result.json"))
    check(
        files and len({p.parent for p in files}) == len(files),
        "Expected one result per task folder",
    )
    suite = LOCK["suites"][args.suite]
    for path in files:
        result = json.loads(path.read_text())
        case = result["task_id"]
        check(
            case == path.parent.name
            and result["task_sha256"] == suite["tasks"][case]
            and result["suite_sha256"] == suite["sha256"]
            and result["policy_sha256"] == LOCK["policy"][arm]
            and result["code_sha256"] == LOCK["code"][variant(args.suite, arm)],
            "Protocol mismatch",
        )
        if args.suite == "stress":
            check(
                result["status"] == "completed" and not result.get("usage_unknown_attempts"),
                "Incomplete stress run",
            )
            correct, asked = result["score"]["right"], result["score"]["asked"]
            check(
                asked == sizes[case] and 0 <= correct <= asked, "Unexpected stress denominator"
            )
        else:
            correct, asked = score(path, result, prompts[case], sizes[case], args.suite)
        i, o = result["input_tokens"], result["output_tokens"]
        output.writerow([case, arm, i, o, i + o, result["mcp_requests"], correct, asked])


if __name__ == "__main__":
    main()
