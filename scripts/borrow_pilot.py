"""Development-only ContextRender / ToolCacheAgent pilot, one isolated process per arm."""

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from exp_core import runner
from exp_core.lab import harness
from exp_core.lab.factors import degrade_contract
from ours import publication as pub

OUT = ROOT / "results/borrow-pilot"
PLAN = json.loads((ROOT / "configs/trials/borrow-pilot-contract.json").read_text())


def inferred(truth, level):
    # Routing, credentials and key support stay supplied by the host. This
    # experiment replaces freshness/resource metadata only for planned tools.
    projected = degrade_contract(truth, "full")
    for name, spec in projected.items():
        plan = PLAN.get(name, {})
        if spec["kind"] == "read":
            spec["fresh_class"] = plan.get("fresh_class") or "strict"
        spec["reads"] = plan.get("reads", [])
        spec["affects"] = plan.get("affects", [])
    return projected


def tokens(value):
    if isinstance(value, str):
        return {value} if 3 <= len(value) <= 100 and not value.isspace() else set()
    if isinstance(value, (dict, list)):
        values = value.values() if isinstance(value, dict) else value
        return set().union(*(tokens(item) for item in values))
    return set()


class Selector:
    def __init__(self, mode):
        self.mode = mode
        self.sources = {}
        self.uses = Counter()
        self.stats = Counter()
        self.cost = None
        if mode in ("cost", "reuse_cost"):
            import tiktoken

            self.cost = tiktoken.get_encoding("cl100k_base")

    def observe(self, calls):
        for call in calls:
            for value in tokens(call.get("arguments", {})):
                matches = self.sources.get(value, [])
                if matches:
                    self.uses[matches[0]] += 1 / len(matches)
                    self.stats["observed_matches"] += 1

    def publish(self, runtime, scope, budget, shown, visible, limit, **kw):
        original = pub.collect_replacements(
            runtime, scope, budget, shown, visible, limit, **kw
        )
        candidates = []
        sources = defaultdict(list)
        for pos, (identity, value) in enumerate(runtime.iter_valid_reads()):
            sc, name, args = json.loads(identity)
            if sc not in ({scope} if isinstance(scope, str) else scope):
                continue
            key = (identity, pub.version_of(value))
            for token in tokens(value):
                sources[token].append(key)
            if identity in shown:
                continue
            rank = (
                pub.related(
                    args,
                    kw["question"] or "",
                    ((kw["history"] or {}).get(identity) or {}).get("asked_with", []),
                    match=kw["match"],
                )
                if kw["question"] is not None
                else 0
            )
            reuse = self.uses[key] if self.mode in ("reuse", "reuse_cost") else 0
            if rank is None and not reuse:
                continue
            item = {"call": name, "arguments": pub._arguments(args)}
            if visible.get(identity) in (True, key[1]):
                item["shown_earlier"] = True
            else:
                item["values"] = pub.redact(pub.key_values(value, kw["full_max_bytes"]))
            encoded = json.dumps(item)
            score = (2 - rank if rank is not None else 0) + 2 * (1 - math.exp(-reuse))
            if self.cost:
                score /= max(1, len(self.cost.encode_ordinary(encoded)))
            hits = runtime.hits_of(identity) if kw["order"] == "hits" else 0
            candidates.append(
                (-score, -hits, pos, len(encoded.encode()), identity, item)
            )
        self.sources = {k: list(reversed(v)) for k, v in sources.items()}
        self.stats["decisions"] += 1
        if self.mode == "base":
            return original
        used, items, ids = 0, [], []
        for _, _, _, size, identity, item in sorted(candidates):
            if used + size > budget:
                if self.mode in ("skip", "cost", "reuse_cost"):
                    continue
                break
            items.append(item)
            ids.append(identity)
            used += size
            if len(ids) == limit:
                break
        self.stats["set_changed"] += set(original[2]) != set(ids)
        self.stats["order_changed"] += original[2] != ids
        return items, used, ids


def live(task, mode, contract, budget=None):
    selector = Selector(mode)
    generate = runner.generate

    def observed(*args, **kw):
        result, usage = generate(*args, **kw)
        selector.observe(result["calls"])
        return result, usage

    dest = OUT / "live" / task / (mode + "-" + contract)
    policy = runner.resolve_policy("ours", {"scheduler": "unified_team"})
    if budget is not None:
        policy["scheduler"]["publish"]["budget_bytes"] = budget
        dest = dest.with_name(dest.name + f"-b{budget}")
    with (
        patch.object(runner, "collect_replacements", selector.publish),
        patch.object(runner, "generate", observed),
        patch.object(
            runner,
            "degrade_contract",
            inferred if contract == "inferred" else degrade_contract,
        ),
    ):
        row = runner.run_task(
            "lab",
            task,
            "haiku",
            "ours",
            dest,
            policy=policy,
            case_split="dev",
            lab_options={"audit": True},
            case_id=task,
        )
    (dest / (row["run_id"] + ".selector.json")).write_text(json.dumps(selector.stats))
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("mode", choices=["base", "reuse", "skip", "cost", "reuse_cost"])
    parser.add_argument("contract", choices=["full", "inferred"])
    parser.add_argument("--budget", type=int)
    a = parser.parse_args()
    live(a.task, a.mode, a.contract, a.budget)
