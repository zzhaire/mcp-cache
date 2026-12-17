"""Reference driver shim. Only pass current user text, proposed calls and live responses to Plan."""

import json, sys, hashlib
from contextlib import contextmanager
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from trial16 import check, local, write
from guard import logged_out
import final19
from engine22 import Stage, Roster


@contextmanager
def adapt(mode, dest):
    stats = Counter()
    rows = []
    TS = local.TurnScript
    take, record = TS.next_calls, TS.record
    raw = check.comp.runner.MCP.tool
    init = local.Access.__init__
    agent = check.agent
    measure = check.comp.measure
    access = None
    info = {}

    def bind(a, *args, **kw):
        nonlocal access
        init(a, *args, **kw)
        access = a

    raw_call = local.Access.call
    active = {}

    def deliver(a, n, args, op):
        value = raw_call(a, n, args, op)
        entry = active.get(id(args))
        if entry:
            entry.feed(a, n, args, value)
            if entry.closed:
                for c in entry.work:
                    active.pop(id(c["arguments"]), None)
        return value

    def factory(t):
        actor = agent(t)

        def generate(model, context, trace, *args, **kw):
            prefix, body = context.rsplit("Conversation:\n", 1)
            messages = json.JSONDecoder().raw_decode(body)[0]
            info["q"] = next(
                m["content"] for m in reversed(messages) if m["role"] == "user"
            )
            info["tools"] = set()
            if "Available tools:\n" in prefix:
                toolset = json.JSONDecoder().raw_decode(
                    prefix.split("Available tools:\n", 1)[1]
                )[0]
                info["tools"] = {t["name"] for t in toolset}
            info.pop("binding", None)
            response, usage = actor(model, context, trace, *args, **kw)
            entry = info.pop("binding", None)
            if entry:
                assert entry.work == response["calls"]
                for c in entry.work:
                    active[id(c["arguments"])] = entry
                response = dict(response, calls=entry.work)
            return response, usage

        return generate

    def step(s):
        if not hasattr(s, "_plan"):
            s._plan = Stage(info["q"], info["tools"], mode, stats, info["roster"])
        while True:
            calls = take(s)
            if not calls or s._recovering:
                return calls
            planned = s._plan.before(calls, access)
            if hasattr(s._plan.plan, "bind"):
                info["binding"] = s._plan.plan.bind(planned, access)
            if planned or mode != "compact":
                # A real local planning decision: consume the original decision step.
                # No completion notice or invented tool result for unissued queries.
                if not planned:
                    stats["local_steps"] += 1
                return planned

    def save(s, calls, values):
        orig, results, retry = s._plan.after(calls, values)
        record(s, orig, results)
        if retry:
            s.queue.insert(0, (retry, False))

    evidence = {}

    def wire(self, n, a, control=False):
        v = raw(self, n, a, control)
        if n == "lab_oracle":
            # Post-run observer only, nothing is returned to the planner.
            outcome = v["world"]

            def digest(obj):
                return hashlib.sha256(
                    json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()

            events = outcome["applied_events"]
            evidence.update(
                now=outcome["now"],
                delivered_events=len(events),
                unapplied=outcome["unapplied_events"],
                event_trace=digest(events),
                fail_trace=digest(outcome["fault_hits"]),
                answers=digest(a["answers"]),
                attempts=digest(
                    [
                        {
                            k: v
                            for k, v in w.items()
                            if k in ("tool", "turn", "outcome", "arguments")
                        }
                        for w in outcome["write_attempts"]
                    ]
                ),
            )
        if n == "lab_advance":
            stats["steps"] += 1
        if not control:
            tool = a["name"] if n == "invoke" else n
            stats["paid"] += 1
            stats[tool] += 1
            if tool == "bank_get_balance" and v.get("ok"):
                stats["balances"] += 1
        return v

    def one(arm, s, k, t, p):
        nonlocal access
        access = None
        stats.clear()
        active.clear()
        info.clear()
        info["roster"] = Roster()
        evidence.clear()
        r = measure(arm, s, k, t, p)
        assert stats["paid"] == r["requests"] and evidence
        fields = "passed requests m1_hits m2_hits m3_hits m4_hits prefetch published audited_deliveries stale_values after_revocation audit_check_failed failures".split()
        counts = "paid balances auth_login lab_list_tools bank_list_accounts shop_list_items shop_get_item spotify__show_playlist_library spotify__show_song spotify__search_songs supervisor__show_profile supervisor__show_account_passwords discovery exhausted scan cover fallback direct selected sorted local_steps steps bound_rosters".split()
        rows.append(
            dict(
                mode=mode,
                suite=s,
                case=k,
                **{f: r[f] for f in fields},
                **{f: stats[f] for f in counts},
                **evidence,
            )
        )
        return r

    with (
        patch.object(local.Access, "__init__", bind),
        patch.object(local.Access, "call", deliver),
        logged_out(),
        patch.object(check, "agent", factory),
        patch.object(TS, "next_calls", step),
        patch.object(TS, "record", save),
        patch.object(check.comp.runner.MCP, "tool", wire),
        patch.object(check.comp, "measure", one),
    ):
        yield
    write(dest, rows)


def run(mode, part, out):
    out.mkdir(parents=True, exist_ok=True)
    if part == "twins":
        import twins21

        with patch.object(twins21, "adapt", adapt):
            return twins21.run(mode, out)
    with adapt(mode, out / f"{mode}-{part}.csv"):
        if part == "collections":
            import collection_edges

            collection_edges.test("final", out / mode)
        else:
            final19.main(part, out / mode)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
