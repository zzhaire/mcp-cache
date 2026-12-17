"""Metered bank experiments with unchanged MCP server, script and oracle."""

import csv
import json
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v5"))
from study import check, config
from exp_core.access import Access
from policies import Window, BAL


class Trial:
    def __init__(self, arm):
        self.arm = arm
        self.cache = Window(arm)
        self.pending = {}
        self.bound = None
        self.calls = 0
        self.rpcs = 0

    def agent(self, t):
        actor = check.agent(t)
        parallel = bool(t.get("parallel"))

        def decide(model, context, trace, **kwargs):
            answer, usage = actor(model, context, trace, **kwargs)
            # Do not use fixture events, future demands, hidden state, or scores.
            if not parallel and any(c["name"] == BAL for c in answer["calls"]):
                messages = json.loads(context.split("Conversation:\n", 1)[1])
                text = next(
                    m["content"] for m in reversed(messages) if m["role"] == "user"
                )
                allowed = self.cache.eligible_batch(text, answer["calls"])
                for call in answer["calls"]:
                    if call["name"] == BAL:
                        self.pending[id(call["arguments"])] = allowed
            return answer, usage

        return decide

    def intercept(self, original):
        def call(host, name, args, op):
            runtime = host.runtime
            c = self.cache
            c.begin(runtime.turn)
            if name != BAL:
                if name == "bank_transfer" or (
                    name in ("auth_login", "auth_logout") and args.get("app") == "bank"
                ):
                    c.barrier()
                return original(host, name, args, op)
            self.calls += 1
            spec = host.lab_contract.get(name, {})
            key = args.get("account")
            allow = self.pending.pop(id(args), False)

            def binding():
                return (
                    host.scope_for(BAL),
                    host.subject_of(BAL),
                    host.tokens.get("bank"),
                    runtime.auth_epoch,
                )

            runtime._lapse_authorizations()
            if self.bound != binding():
                c.invalidate()
                self.bound = binding()
            eligible = (
                spec.get("kind") == "read"
                and spec.get("principal") == "bank"
                and spec.get("fresh_class") == "slow"
                and set(args) == {"account"}
                and type(key) is str
                and all(self.bound[:3])
                and runtime._authorized_until.get("bank", 0) > runtime.clock()
            )
            result = c.take(key, runtime.clock(), allow and eligible)
            if result is not None:
                return dict(account=key, balance=result)
            try:
                result = original(host, name, args, op)
            except Exception:
                c.barrier()
                raise
            if self.bound != binding():
                c.barrier()
                self.bound = binding()
            if (
                eligible
                and isinstance(result, dict)
                and result.get("account") == key
                and type(result.get("balance")) is int
            ):
                c.observe(key, result["balance"], runtime.clock())
            return result

        return call


def run(part, arm, folder):
    original = check.comp.measure
    mcp = check.comp.runner.MCP
    base = mcp.tool

    def measure(a, suite, case, task, policy):
        trial = Trial(arm)

        def count(self, name, arguments, control=False):
            if not control and name == "invoke" and arguments.get("name") == BAL:
                trial.rpcs += 1
            return base(self, name, arguments, control)

        with (
            patch.object(check.comp, "scripted_agent", trial.agent),
            patch.object(Access, "call", trial.intercept(Access.call)),
            patch.object(mcp, "tool", check.guarded_call(count)),
        ):
            out = original(a, suite, case, task, policy)
        assert not trial.pending
        return dict(
            **out,
            bank_demands=trial.calls,
            bank_rpc=trial.rpcs,
            window_hits=trial.cache.hits,
            detected=trial.cache.changes,
        )

    with (
        patch.object(check, "client_policy", lambda _: config("receipts")),
        patch.object(check.comp, "measure", measure),
    ):
        check.run(part, arm, folder)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
