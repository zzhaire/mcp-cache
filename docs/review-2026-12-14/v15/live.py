"""Local prefetch extension. Reference script is a shadow comparator on delegated steps."""

from pathlib import Path
import sys, json, hashlib
from unittest.mock import patch
from collections import Counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v12"))
from replay import run, check, local, write, read
from hostplan import HostPlan, APP
from respond import Response
from owned import OwnedPlan, OwnedResult
from ours import client_reuse
import tiktoken

tok = tiktoken.get_encoding("o200k_base")


def trial(part, mode, folder):
    runner = check.comp.runner
    pre = client_reuse.eligible_history
    start = local.Planner.start
    actor0 = check.agent
    access0 = local.Access.call
    measure0 = check.comp.measure
    row0 = runner.run_task
    result = OwnedResult() if mode == "owned" else Response()
    tables = {}
    metrics = Counter()
    batch = []
    active = False
    host = None
    route = None
    trace_hash = None

    def hook(history, q, kind, access, speaker, task, step, tools):
        nonlocal active
        candidates = pre(history, q, kind, access, speaker, task, step, tools)
        if active and step > 0:
            host.observe(batch)
        batch.clear()
        active = False
        if step == 0 and kind == "precise":
            host.begin(q, access, speaker, task, tools, bool(candidates))
            result.begin(q, access)
        elif candidates:
            host.finish()
        return candidates

    def bind(obj, *args):
        nonlocal route
        route = obj
        return start(obj, *args)

    def observe(acc, name, args, op):
        nonlocal active
        try:
            r = access0(acc, name, args, op)
        except Exception:
            if active:
                result.clear()
                host.finish()
            raise
        if active:
            result.capture(name, args, r)
        if active and name in set(APP) | {"bank_transfer", "shop_place_order"}:
            batch.append((dict(name=name, arguments=args), r))
        return r

    def actor(t):
        shadow = actor0(t)

        def decide(model, context, trace, **kw):
            nonlocal active
            if active:
                host.observe(batch)
            batch.clear()
            active = False
            routes = {}
            if route and route.host and route.bind(route.host):
                routes = route.routes.get(None, {})
            candidate = host.decide(routes) if not t.get("parallel") else None
            # Planner commits before the test harness can see the next scripted step.
            payload = None
            if candidate:
                stage, calls = candidate
                payload = dict(calls=calls, done=False, answer="")
            answer = (
                result.answer() if not t.get("parallel") and not candidate else None
            )
            reference, usage = shadow(model, context, trace, **kw)
            trace_hash.update(json.dumps(reference["calls"], sort_keys=True).encode())
            count = len(tok.encode_ordinary(context))
            metrics["frames"] += 1
            metrics["input"] += count
            if payload is not None:
                if payload != reference:
                    # Keep divergences visible; never silently swap the proposal for the answer key.
                    metrics["drift"] += 1
                    print("plan divergence", flush=True)
                    raise AssertionError(
                        (
                            t["id"],
                            stage,
                            [c["name"] for c in calls],
                            [c["name"] for c in reference["calls"]],
                        )
                    )
                metrics[stage] += 1
                metrics["auto"] += 1
                metrics["reads"] += len(calls)
                metrics["bypassed"] += count
                if any(c["name"] == "bank_get_balance" for c in calls):
                    metrics["bank_batches"] += 1
            elif answer is not None:
                if not reference["done"] or reference["calls"]:
                    raise AssertionError((t["id"], "premature completion"))
                payload = dict(done=True, calls=[], answer=answer)
                metrics["rendered"] += 1
                metrics["render_tokens"] += count
            else:
                payload = reference
            if payload["done"]:
                result.clear()
                host.finish()
            else:
                active = True
            return payload, usage

        return decide

    def task(*a, **kw):
        row = row0(*a, **kw)
        metrics["logical"] = row["logical_tool_calls"]
        return row

    def measure(arm, suite, k, t, p):
        result.clear()
        nonlocal host, active, route, trace_hash
        host = OwnedPlan("batch") if mode == "owned" else HostPlan("batch")
        route = None
        active = False
        batch.clear()
        metrics.clear()
        trace_hash = hashlib.sha256()
        r = measure0(arm, suite, k, t, p)
        tables[k] = dict(
            trajectory=trace_hash.hexdigest(),
            **{
                k: metrics[k]
                for k in "frames auto reads bank_batches point directory detail logical input bypassed drift rendered render_tokens".split()
            },
        )
        return r

    dest = folder / mode
    dest.mkdir(exist_ok=True, parents=True)
    with (
        patch.object(client_reuse, "eligible_history", hook),
        patch.object(local.Planner, "start", bind),
        patch.object(local.Access, "call", observe),
        patch.object(check, "agent", actor),
        patch.object(check.comp, "measure", measure),
        patch.object(runner, "run_task", task),
    ):
        run(part, "both", dest)
    rows = read(dest / f"{part}-both.csv")
    write(
        folder / f"{part}-{mode}.csv",
        [dict(r, host_plan=mode, **tables[r["case"]]) for r in rows],
    )


if __name__ == "__main__":
    trial(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
