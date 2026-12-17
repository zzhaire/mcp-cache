"""Replay B0/B0-P against recorded replies, never contacting a model or service.
The no_success count isolates one flaw. Remaining reads are NOT validated hits.
"""
import json
import sys
from collections import Counter, deque
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from exp_core.access import Access
from exp_core.lab.harness import build_runtime
from exp_core.lab.session import TaskScopes
from exp_core.runner import avoidable_repeat
from exp_core.runtime import AccessFailure
from ours.publication import asks_recheck


def review(path):
    row = json.loads(path.read_text())
    assert row["method"] == "bare"
    rt = build_runtime(row["policy"])
    replies = deque()
    ledger, successes, previous = {}, set(), {}
    counts = Counter(runs=1)

    def invoke(name, args):
        tool, payload = replies.popleft()
        assert name == tool
        return payload

    with path.with_name(row["run_id"] + ".jsonl").open() as trace:
        for event in map(json.loads, trace):
            if event["kind"] == "mcp":
                params = event["request"]["params"]
                kind = params.get("name")
                if kind in ("benchmark_init", "invoke"):
                    data = json.loads(event["response"]["result"]["content"][0]["text"])
                    if kind == "benchmark_init":
                        contract = data["contract"]
                        turns = data["turns"]
                        if data.get("instructions"):
                            turns[0] = data["instructions"] + "\n\n" + turns[0]
                        access = Access(rt, "lab", "lab", invoke, lab_contract=contract)
                        scopes = TaskScopes("lab", data.get("tasks"), "none", contract, rt, access)
                    else:
                        replies.append((params["arguments"]["name"], data))
                continue
            if event["kind"] != "action":
                continue
            turn, name, args = event["turn"], event["name"], event["arguments"]
            scopes.enter(turn)
            if not replies:  # locally rejected unknown tool
                continue
            is_read = access.readonly(name, args)
            if is_read:
                key = json.dumps([access.scope_for(name), name, args], sort_keys=True)
                epochs = rt.auth_epoch, rt.data_epoch
                counts["reads"] += 1
                if key in ledger:
                    if avoidable_repeat(ledger, key, *epochs, asks_recheck(turns[turn])):
                        if "[redacted]" in key:
                            counts["masked_flags"] += 1
                        counts["flagged"] += 1
                        if (key, epochs) not in successes:
                            counts["no_success"] += 1
                            assert previous[key] is False
                            counts["masked"] += int("[redacted]" in key)
                        if not previous[key]:
                            counts["last_error"] += 1
                    else:
                        counts["other"] += 1
                ledger[key] = epochs
            try:
                access.call(name, args, str(rt.stats["logical_calls"] + 1))
                ok = True
            except AccessFailure:
                ok = False
            assert not replies
            if is_read:
                previous[key] = ok
                if ok:
                    successes.add((key, epochs))
    assert counts["reads"] == row["read_calls"]
    assert counts["other"] == row["necessary_repeat_reads"]
    counts["reported"] = row["avoidable_repeat_reads"]
    if counts["flagged"] != counts["reported"]:
        # Redacted inputs may collapse distinct call identities. Exclude the
        # entire run from the numerator; keep its reported denominator.
        counts["mismatch"] = 1
        print("excluded from lower bound", row["run_id"], row["case_id"],
              counts["flagged"], counts["reported"], counts["masked_flags"])
        counts["no_success"] = 0
    else:
        counts["no_success"] -= counts["masked"]
    counts["affected_runs"] = int(counts["no_success"] > 0)
    return counts


if __name__ == "__main__":
    with patch("exp_core.runtime.time.sleep", return_value=None):
        for arm in ("b0", "b0p"):
            total = Counter()
            for group in ("opencode", "claude", "codex-relay"):
                root = Path("results") / f"smoke-paratera-{group}-ds41" / arm
                counts = sum((review(p) for p in root.rglob("*.result.json")), Counter())
                assert counts["runs"] == 18
                print(arm, group, counts)
                total.update(counts)
            print(arm, total)
