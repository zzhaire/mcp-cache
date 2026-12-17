"""Reference driver shim. Only pass current user text, proposed calls and live responses to Plan."""

import json, sys, hashlib
from contextlib import contextmanager
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from trial16 import check, local, read, write
from guard import logged_out
import final19
from plan21 import Plan, ONE, LIB, intent
from top21 import Top, MODES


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
            return actor(model, context, trace, *args, **kw)

        return generate

    def step(s):
        if not hasattr(s, "_plan"):
            chosen = mode
            if mode == "joint":
                objective = intent(info["q"])
                chosen = "rapid" if objective and objective[0] == "play" else "direct"
            s._plan = (Top if chosen in MODES else Plan)(
                info["q"], info["tools"], chosen, stats
            )
        while True:
            calls = take(s)
            if not calls or s._recovering:
                return calls
            planned = s._plan.before(calls, access)
            if planned:
                return planned

    def save(s, calls, values):
        orig, results, retry = s._plan.after(calls, values)
        for c, v in zip(orig, results, strict=True):
            if c["name"] == ONE:
                info["songs"].update(
                    json.dumps([c["arguments"], v], sort_keys=True).encode()
                )
        record(s, orig, results)
        if retry:
            s.queue.insert(0, (retry, False))

    def wire(self, n, a, control=False):
        v = raw(self, n, a, control)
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
        info.clear()
        info["songs"] = hashlib.sha256()
        r = measure(arm, s, k, t, p)
        assert stats["paid"] == r["requests"]
        fields = "passed requests m1_hits m2_hits m3_hits m4_hits prefetch published audited_deliveries stale_values after_revocation audit_check_failed failures".split()
        counts = "paid balances auth_login lab_list_tools bank_list_accounts shop_list_items shop_get_item spotify__show_playlist_library spotify__show_song spotify__search_songs supervisor__show_profile supervisor__show_account_passwords discovery exhausted scan cover fallback direct selected sorted".split()
        rows.append(
            dict(
                mode=mode,
                suite=s,
                case=k,
                **{f: r[f] for f in fields},
                **{f: stats[f] for f in counts},
                songs=info["songs"].hexdigest(),
            )
        )
        return r

    with (
        patch.object(local.Access, "__init__", bind),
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
    with adapt(mode, out / f"{mode}-{part}.csv"):
        if part == "collections":
            import collection_edges

            collection_edges.test("final", out / mode)
        else:
            final19.main(part, out / mode)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
