"""Replace only the first decision turn in memory. Local MCP, original task and judge."""

from pathlib import Path
import json, sys, hashlib
from collections import Counter, defaultdict
from unittest.mock import patch
from trial16 import check, local, run, read, write
from intent import compile_read, steps, render, BAL, ITEM

SOURCES = {
    "lab-real-v3": "*/{}/ours",
    "lab-real-v4-default": "*/{}/ours",
    "lab-real-v4-adapted": "*/{}/ours",
    "receipts-nOd3PL": "{}/receipts",
}
LIST = "bank_list_accounts"


def archive(source, key, q, plan):
    files = list(Path("results", source).glob(SOURCES[source].format(key) + "/*.jsonl"))
    if not files:
        return None
    assert len(files) == 1
    events = list(map(json.loads, files[0].read_text().splitlines()))
    start = next(
        e
        for e in events
        if e.get("kind") == "mcp"
        and e["request"].get("params", {}).get("name") == "benchmark_init"
    )
    assert (
        json.loads(start["response"]["result"]["content"][0]["text"])["turns"][0] == q
    )
    batches = defaultdict(list)
    for e in events:
        if e.get("kind") != "action" or e["turn"] != 0:
            continue
        name, args = e["name"], e["arguments"]
        if name == "auth_login":
            a = next(
                c["arguments"]
                for c in plan["login"]
                if c["arguments"]["app"] == args["app"]
                and c["arguments"]["username"] == args["username"]
            )
            args = a.copy()
        else:
            assert name in {
                BAL,
                LIST,
                *ITEM.values(),
                "shop_list_items",
                "shop_list_orders",
                "ref_get_rate",
            }
        batches[e["step"]].append(dict(name=name, arguments=args))
    assert batches
    return [batches[i] for i in range(max(batches) + 1)]


def trial(part, source, out):
    tasks = check.cases
    actor0 = check.agent
    raw = check.comp.runner.MCP.tool
    answer = local.TurnScript.answer
    record = local.TurnScript.record
    data = {}
    plans = {}
    first = Counter()
    prior = source in SOURCES

    def subset(part):
        for suite, key, t in tasks(part):
            p = (
                None
                if suite == "probe" or t.get("parallel")
                else compile_read(t["turns"][0])
            )
            if prior:
                if not p:
                    continue
                bs = archive(source, key, t["turns"][0], p)
                if not bs:
                    continue
            elif p:
                bs = steps(p)
            if p:
                plans[key] = (p, bs)
            data[key] = dict(
                compiled=int(bool(p)),
                initial=0,
                lists=0,
                live=0,
                products=0,
                evidence="",
                complete=0,
            )
            yield suite, key, t

    def actor(t):
        key = t["id"]
        if key not in plans:
            return actor0(t)
        p, bs = plans[key]
        first.clear()
        # Supply only an executable script for the opening turn. Preserve downstream login state.
        script = dict(steps=bs, answer="", intent=p, observed=[], no_recover=prior)
        return actor0(dict(t, gold=[script, *t["gold"][1:]]))

    def meter(self, name, args, control=False):
        r = raw(self, name, args, control)
        if not control:
            n = args["name"] if name == "invoke" else name
            first["all"] += 1
            first[n] += 1
            if n == BAL and r.get("ok"):
                first["live"] += 1
        return r

    def observe(obj, calls, results):
        record(obj, calls, results)
        if "intent" not in obj.turn:
            return
        again = []
        for c, v in zip(calls, results, strict=True):
            if isinstance(v, dict) and "error" in v:
                if (
                    not prior
                    and v["error"] == "rate_limited"
                    and not getattr(obj, "tried", False)
                ):
                    again.append(c)
            elif c["name"] != "auth_login":
                obj.turn["observed"].append((c["name"], c["arguments"], v))
        if again:
            obj.tried = True
            obj.queue.insert(0, (again, True))

    def finish(obj):
        if "intent" not in obj.turn:
            return answer(obj)
        plan = obj.turn["intent"]
        key = next(k for k, (p, bs) in plans.items() if p is plan)
        values = {}
        pending = plan["reads"].copy()
        for n, a, v in obj.turn["observed"]:
            for i, r in enumerate(pending):
                if (n, a) == (r["name"], r["arguments"]):
                    values[pending.pop(i)["as"]] = v
                    break
        result = render(plan, values)
        data[key].update(
            initial=first["all"],
            lists=first[LIST],
            live=first["live"],
            products=sum(first[n] for n in set(ITEM.values())),
            evidence=hashlib.sha256(
                json.dumps(values, sort_keys=True).encode()
            ).hexdigest(),
            complete=int(result is not None),
        )
        return result or "Insufficient evidence."

    dest = out / source
    with (
        patch.object(check, "cases", subset),
        patch.object(check, "agent", actor),
        patch.object(check.comp.runner.MCP, "tool", meter),
        patch.object(local.TurnScript, "record", observe),
        patch.object(local.TurnScript, "answer", finish),
    ):
        run(part, "strict", dest)
    rows = read(dest / f"{part}-strict.csv")
    keep = "case suite passed requests paid prefetch m2_hits published ok_bank_get_balance stale_values after_revocation audit_check_failed failures trajectory".split()
    write(
        out / f"{source}-{part}.csv",
        [
            dict(source=source, **{k: r[k] for k in keep}, **data[r["case"]])
            for r in rows
        ],
    )


if __name__ == "__main__":
    trial(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
