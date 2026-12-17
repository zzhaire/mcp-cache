"""Research arm: learn only a sequence of owned account IDs; always fetch every balance."""

from pathlib import Path
from unittest.mock import patch
import sys, subprocess
from trial16 import run, local, check, read, write
from hostplan import ACCOUNTS, BAL, CURRENCIES, LIST, parse
from respond import normalize
from owned import mine
from stress14 import bank
from test19 import attempt


class Roster:
    def __init__(self):
        self.scope = None
        self.names = self.route = self.pending = None
        self.observed = []
        self.saved = 0

    def bind(self, a):
        rt = a.runtime
        identity = (
            id(a),
            a.scope,
            a.scope_for(BAL),
            a.subject_of(BAL),
            a.tokens.get("bank"),
            rt.auth_epoch,
        )
        if identity != self.scope:
            self.names = self.route = None
            self.observed = []
            self.scope = identity
        return (
            all(identity[:5])
            and a.scope_for(ACCOUNTS) == a.scope_for(BAL)
            and rt._authorized_until.get("bank", 0) > rt.clock()
            and all(
                a.lab_contract.get(n, {}).get("principal") == "bank"
                for n in (BAL, ACCOUNTS)
            )
        )

    def observe(self, a, n, args, r):
        if not self.bind(a):
            return
        if n == ACCOUNTS:
            self.names = (
                [x["account"] for x in mine(r, a.subject_of(BAL))]
                if isinstance(r, list)
                else []
            )
            self.observed = []
            self.route = None
        if (
            n == BAL
            and self.names
            and isinstance(r, dict)
            and r.get("account") == args.get("account")
            and "balance" in r
        ):
            self.observed.append(args["account"])
            if sorted(self.names) == sorted(self.observed):
                self.route = tuple(self.observed)
                self.names = None

    def apply(self, a, q, calls):
        if self.pending:
            route = [c["arguments"]["account"] for c in calls if c["name"] == BAL]
            if route != list(self.pending):
                raise RuntimeError("unconfirmed route")
            self.pending = None
        if not self.bind(a) or not self.route or not calls:
            return calls
        if any(
            c["name"] not in (ACCOUNTS, CURRENCIES, LIST) or c["arguments"]
            for c in calls
        ):
            return calls
        data = parse(normalize(q))
        if not data or data[0] or (ACCOUNTS, None) not in data[1]:
            return calls
        if sum(c["name"] == ACCOUNTS for c in calls) != 1:
            return calls
        self.pending = self.route
        self.saved += 1
        return [c for c in calls if c["name"] != ACCOUNTS]


def tests(part, out):
    runner = check.comp.runner
    raw = local.Access.call
    run0 = runner.run_task
    hook = local.Planner.start
    state = {}

    def bind(self, turn, speaker, q):
        state["q"] = q
        return hook(self, turn, speaker, q)

    def see(a, n, args, op):
        r = raw(a, n, args, op)
        state["host"] = a
        state["map"].observe(a, n, args, r)
        return r

    from owned import OwnedPlan

    decide = OwnedPlan.decide
    filter0 = local.Planner.filter

    def proposal(obj, routes):
        action = decide(obj, routes)
        if (
            action
            and any(c["name"] == ACCOUNTS for c in action[1])
            and state["map"].route
        ):
            obj.finish()
            return None
        return action

    def prune(obj, calls):
        real = filter0(obj, calls)
        if "q" not in state or "host" not in state or real is None:
            return real
        return state["map"].apply(state["host"], state["q"], real)

    def task(*args, **kw):
        state.clear()
        state["map"] = Roster()
        r = run0(*args, **kw)
        assert not state["map"].pending
        return r

    with (
        patch.object(runner, "run_task", task),
        patch.object(local.Access, "call", see),
        patch.object(local.Planner, "start", bind),
        patch.object(local.Planner, "filter", prune),
        patch.object(OwnedPlan, "decide", proposal),
    ):
        attempt(part, out / "route")


def fixture(m):
    t = bank("bank_deposit" if m == "trigger" else "bank_mixed", 38101)
    t["id"] = "route-" + m
    if m == "trigger":
        key = t["gold"][1]["steps"][-1][0]["arguments"]["account"]
        t["events"].append(
            dict(
                kind="deposit",
                account=key,
                amount=37,
                after_call=dict(tool=ACCOUNTS, nth=2),
            )
        )
        for rule in t["expected"]["answers"][1:]:
            price = next(k for k, v in rule["labels"].items() if v == key)
            del rule["labels"][price]
            rule["labels"][str(int(price) + 37)] = key
            rule["contains"] = [
                i + 37 if i == int(price) else i for i in rule["contains"]
            ]
    return t


def spot(on, out):
    launch = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for m in ["regular", "trigger"]:
            selected = m
            t = fixture(m)
            yield "spot", t["id"], t

    def start(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--fixture",
                selected,
                *cmd[3:],
            ]
        return launch(cmd, *a, **kw)

    with patch.object(check, "cases", cases), patch.object(subprocess, "Popen", start):
        (tests if on else attempt)("index", out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = fixture(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    elif sys.argv[1] in ("control", "new"):
        spot(sys.argv[1] == "new", Path(sys.argv[2]))
    else:
        tests(sys.argv[1], Path(sys.argv[2]))
