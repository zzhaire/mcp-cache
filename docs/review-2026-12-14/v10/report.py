"""Isolated counterfactuals only. No production use. No server or judge hooks."""

import copy, sys
from pathlib import Path
from unittest.mock import patch
from collections import Counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v9"))
from meter import BAL, LIST, check, config, write, read
from exp_core.access import Access
from ours.balance_wave import valid_balance

ARMS = ("live", "wave", "full", "directory")


class Trial:
    def __init__(self, arm):
        assert arm in ARMS
        self.arm = arm
        self.hits = Counter()
        self.rpc = Counter()
        self.turn = None
        self.bound = None
        self.tags = {}
        self.reset()

    def reset(self):
        self.start = None
        self.directory = None
        self.cells = {}
        self.names = set()
        self.seen = set()
        self.batch = None

    def agent(self, t):
        actor = check.agent(t)
        order = {g[0]: g for g in t.get("parallel", [])}
        todo = []
        pos = 0

        def decide(*a, **kw):
            nonlocal pos
            if not todo:
                g = order.get(pos, [pos])
                pos = g[-1] + 1
                todo.extend((i, 0, len(g) > 1) for i in g)
            i, phase, concurrent = todo.pop(0)
            result, usage = actor(*a, **kw)
            if not result["done"]:
                todo.append((i, phase + 1, concurrent))
                if concurrent and self.arm == "wave":
                    for c in result["calls"]:
                        if c["name"] == BAL:
                            self.tags[id(c["arguments"])] = (phase, t["agents"][i])
            return result, usage

        return decide

    def intercept(self, original):
        def call(host, name, args, op):
            rt = host.runtime
            if name not in (BAL, LIST):
                spec = host.lab_contract.get(name, {})
                if name in ("auth_login", "auth_logout") or spec.get("kind") != "read":
                    self.reset()
                return original(host, name, args, op)
            if self.arm == "live":
                return original(host, name, args, op)
            rt._lapse_authorizations()
            identity = (
                host.scope,
                host.scope_for(BAL),
                host.subject_of(BAL),
                host.tokens.get("bank"),
                rt.auth_epoch,
            )
            if self.bound != identity:
                self.reset()
                self.bound = identity
            if (
                not all(identity[:4])
                or rt._authorized_until.get("bank", 0) <= rt.clock()
            ):
                self.reset()
                return original(host, name, args, op)
            if self.turn != rt.turn:
                self.turn = rt.turn
                if self.arm == "wave" or self.names != set(self.cells):
                    self.reset()
                self.start = None
                self.seen.clear()
            tag = self.tags.pop(id(args), None)
            key = args.get("account")
            if self.arm == "wave":
                if tag is None or name != BAL:
                    return original(host, name, args, op)
                phase, reader = tag
                if self.batch != phase:
                    self.reset()
                    self.batch = phase
                if (reader, key) in self.seen:
                    self.reset()
                    return original(host, name, args, op)
                self.seen.add((reader, key))
                eligible = True
            else:
                if (
                    name == LIST
                    and self.start is None
                    and self.directory is not None
                    and self.arm == "full"
                ):
                    self.start = self.turn
                    self.hits[name] += 1
                    return copy.deepcopy(self.directory)
                eligible = (
                    self.start == self.turn
                    and key in self.names
                    and key not in self.seen
                )
                if name == BAL:
                    self.seen.add(key)
            if eligible and key in self.cells and set(args) == {"account"}:
                self.hits[BAL] += 1
                return {"account": key, "balance": self.cells[key]}
            try:
                result = original(host, name, args, op)
            except Exception:
                self.reset()
                raise
            if identity != (
                host.scope,
                host.scope_for(BAL),
                host.subject_of(BAL),
                host.tokens.get("bank"),
                rt.auth_epoch,
            ):
                self.reset()
                return result
            if name == LIST:
                if not isinstance(result, list) or not all(
                    isinstance(x, dict) and set(x) == {"account", "owner"}
                    for x in result
                ):
                    self.reset()
                    return result
                if self.directory != result:
                    self.reset()
                self.directory = copy.deepcopy(result)
                self.names = {
                    x["account"] for x in result if "bank+" + x["owner"] == identity[2]
                }
                self.start = self.turn
            elif eligible and valid_balance(key, result):
                self.cells[key] = result["balance"]
            elif not valid_balance(key, result):
                self.reset()
            return result

        return call


def measure(suite, k, t, arm):
    trial = Trial(arm)
    mcp = check.comp.runner.MCP
    orig = mcp.tool

    def count(self, name, arguments, control=False):
        if not control and name == "invoke":
            trial.rpc[arguments["name"]] += 1
        return orig(self, name, arguments, control)

    with (
        patch.object(check.comp, "scripted_agent", trial.agent),
        patch.object(Access, "call", trial.intercept(Access.call)),
        patch.object(mcp, "tool", check.guarded_call(count)),
    ):
        row = check.comp.measure("receipts", suite, k, t, config("receipts"))
    assert not trial.tags
    assert (
        not row["header_checks"] and not row["notifications"] and row["audit_measured"]
    )
    return dict(
        suite=suite,
        task=k,
        arm=arm,
        **{
            k: row[k]
            for k in (
                "passed",
                "requests",
                "stale_values",
                "after_revocation",
                "audited_deliveries",
                "audit_check_failed",
                "prefetch",
                "published",
                "m1_hits",
                "m2_hits",
                "m3_hits",
                "m4_hits",
                "code_sha256",
            )
        },
        balance_rpc=trial.rpc[BAL],
        directory_rpc=trial.rpc[LIST],
        balance_hits=trial.hits[BAL],
        directory_hits=trial.hits[LIST],
    )


if __name__ == "__main__":
    arm = sys.argv[1]
    rows = [
        measure(s, k, t, arm)
        for s, k, t in check.cases("extra")
        if s in ("lab-team-dev", "lab-par")
    ]
    write(Path(sys.argv[2]) / f"script-{arm}.csv", rows)
