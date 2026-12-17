"""Paired, opt-in read planning for the existing parallel MCP fixtures.

Each parallel group explicitly works for one account owner through one shared
host. No change to the environment, the reference turns or the oracle.
"""

import csv
import json
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v5"))
from study import check, config
from exp_core.access import Access
from exp_core.lab.selfcheck import scripted_agent
from ours.balance_wave import Binding, Demand, group, valid_balance

BAL = "bank_get_balance"
READS = {BAL, "ref_get_rate", "shop_get_item", "shop_get_stock", "shop_get_price"}


class Client:
    def __init__(self, joint):
        self.joint = joint
        self.calls = 0
        self.saved = 0
        self.receipts = []
        self.owners = {}
        self.host = None
        self.epoch_token = None
        self.generation = 0

    def binding(self):
        access = self.host
        if not access:
            return None
        token = access.tokens.get("bank")
        if self.epoch_token != token:
            self.generation += 1
            self.epoch_token = token
        subject = access.subject_of(BAL)
        if not token or not subject:
            return None
        return Binding(access.scope, access.scope_for(BAL), subject, self.generation)

    def intercept(self, original):
        def request(access, name, args, op):
            self.host = access
            if name != BAL:
                return original(access, name, args, op)
            self.calls += 1
            waiting = self.owners.pop(id(args), None)
            before = self.binding()
            response = original(access, name, args, op)
            if waiting:
                binding, mailboxes = waiting
                if (
                    before != binding
                    or self.binding() != binding
                    or not valid_balance(args["account"], response)
                ):
                    raise RuntimeError("joint observation failed; abandon this round")
                # Fan-out of this result only, while the original call completes.
                for box in mailboxes:
                    box.append(
                        {"account": response["account"], "balance": response["balance"]}
                    )
                    self.saved += 1
            return response

        return request

    def agent(self, t):
        if not t.get("parallel"):
            return check.agent(t)
        turns = t["gold"]
        groups = {g[0]: g for g in t["parallel"]}
        active = []
        plans = {}
        mail = {}
        pos = 0

        def decide(model, context, trace, **kwargs):
            nonlocal pos
            if not active:
                ids = groups.get(pos, [pos])
                pos = ids[-1] + 1
                for i in ids:
                    active.append((i, scripted_agent({**t, "gold": [turns[i]]})))
                plans.clear()
                mail.clear()
            i, actor = active.pop(0)
            if i in plans:
                # The unchanged scripted reader consumes the last N actual
                # results. Rebuild that view in its own request order.
                calls, indices = plans.pop(i)
                head, raw = context.split("Conversation:\n", 1)
                msgs = json.loads(raw)
                own = [m for m in msgs if m["role"] == "tool"]
                n = len(calls) - len(indices)
                parts = iter(own[-n:] if n else [])
                received = []
                for index, call in enumerate(calls):
                    if index not in indices:
                        entry = next(parts)
                    else:
                        (value,) = mail[(i, index)]
                        entry = dict(
                            role="tool",
                            content=json.dumps(dict(name=BAL, result=value)),
                        )
                    received.append(entry)
                    if call["name"] == BAL:
                        self.receipts.append(
                            (
                                i,
                                index,
                                call["arguments"]["account"],
                                json.loads(entry["content"])["result"],
                            )
                        )
                context = (
                    head
                    + "Conversation:\n"
                    + json.dumps([m for m in msgs if m["role"] != "tool"] + received)
                )
            response, usage = actor(model, context, trace, **kwargs)
            if response["done"]:
                return response, usage
            active.append((i, actor))
            # This adapter supports the single unordered read wave in each
            # declared parallel group. Actions and serial turns never join.
            round_ids = next((g for g in groups.values() if i in g), None)
            if not round_ids:
                return response, usage
            calls = response["calls"]
            if any(c["name"] not in READS for c in calls):
                raise ValueError("parallel adapter requires a read-only wave")
            if i == round_ids[0]:
                self.pending = {}
            plans[i] = (calls, {})
            binding = self.binding()
            kept = []
            for index, call in enumerate(calls):
                if call["name"] == BAL and self.joint and binding:
                    account = call["arguments"]["account"]
                    demand = Demand(t["agents"][i], account, binding, True)
                    key = (binding, account)
                    if key not in self.pending:
                        self.pending[key] = (call["arguments"], [demand])
                    else:
                        owner, other = self.pending[key]
                        if len(group([*other, demand])) == 1:
                            other.append(demand)
                            box = mail[(i, index)] = []
                            self.owners.setdefault(id(owner), (binding, []))[1].append(
                                box
                            )
                            plans[i][1][index] = True
                            continue
                        raise ValueError("ordered demand not supported")
                kept.append(call)
            return {**response, "calls": kept}, usage

        return decide


def measure(case, t, joint):
    client = Client(joint)
    mcp = check.comp.runner.MCP
    with (
        patch.object(check.comp, "scripted_agent", client.agent),
        patch.object(Access, "call", client.intercept(Access.call)),
        patch.object(mcp, "tool", check.guarded_call(mcp.tool)),
    ):
        row = check.comp.measure("receipts", "lab-par", case, t, config("receipts"))
    assert not client.owners
    assert row["notifications"] == row["header_checks"] == 0
    return row, client


if __name__ == "__main__":
    rows = []
    for suite, case, t in check.cases("extra"):
        if suite != "lab-par":
            continue
        base, a = measure(case, t, False)
        alt, b = measure(case, t, True)
        r = dict(
            case=case,
            base_pass=base["passed"],
            joint_pass=alt["passed"],
            base_rpc=base["requests"],
            joint_rpc=alt["requests"],
            base_balance=a.calls,
            joint_balance=b.calls,
            saved=b.saved,
            parallel_receipts=len(a.receipts),
            same_receipts=int(a.receipts == b.receipts),
            stale=alt["stale_values"],
            revoked=alt["after_revocation"],
            code=alt["code_sha256"],
        )
        print(r, flush=True)
        assert (
            r["same_receipts"]
            and a.calls - b.calls == b.saved
            and r["base_rpc"] - r["joint_rpc"] == b.saved
        )
        rows.append(r)
    with (HERE / "parallel.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
