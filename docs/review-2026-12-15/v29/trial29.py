"""Real loopback runs. Retain the v4 original arm and every stress fixture; only instrument and install the Host policy."""

from contextlib import nullcontext
from pathlib import Path
from collections import Counter
from unittest.mock import patch
import importlib, json, csv, sys
import runner22, final19, preserve
from runner22 import check
from exp_core.lab.factors import DeliveryAudit
from exp_core.access import Access
from exp_core.runner import MCP

CORE = "checks extra transfer".split()
MODULES = dict(
    shock="shock22",
    cross="cross24",
    reports="stress25",
    rotate="rotate25",
    quote="challenge26",
    order="ordering26",
    revoke="revoke26",
    triad="switch27",
    payment="payment27",
    profile="profile27",
)
PARTS = (
    CORE
    + "edges collections twins mixed shock cross reports rotate quote order revoke triad payment profile".split()
)


def write(p, rows, fields=None):
    with p.open("w", newline="") as file:
        w = csv.DictWriter(file, fieldnames=fields or list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def run(mode, part, out):
    original = check.comp.measure
    call = MCP.tool
    audit = DeliveryAudit._compare
    init = Access.__init__
    rows = []
    errors = []
    counts = []
    seen = {}
    n = Counter()
    active = None

    def bind(a, *args, **kw):
        nonlocal active
        init(a, *args, **kw)
        active = a

    def send(m, name, args, control=False):
        r = call(m, name, args, control)
        if not control:
            tool = args["name"] if name == "invoke" else name
            n[tool] += 1
            if name == "invoke" and r.get("ok") and active:
                rt = active.runtime
                seen[tool, json.dumps(args["arguments"], sort_keys=True)] = (
                    rt.turn,
                    rt.step,
                )
                if tool == "bank_get_balance":
                    n["_balances"] += 1
        return r

    def note(a, name, args, value, where):
        before = len(a.stale)
        ok = audit(a, name, args, value, where)
        if len(a.stale) > before:
            rt = active.runtime
            prev = seen.get((name, json.dumps(args, sort_keys=True)), ("", ""))
            errors.append(
                dict(
                    mode=mode,
                    part=part,
                    case="",
                    tool=name,
                    where=where,
                    kind=a.stale[-1]["kind"],
                    turn=rt.turn,
                    step=rt.step,
                    prior_turn=prev[0],
                    prior_step=prev[1],
                )
            )
        return ok

    def one(arm, s, k, t, p):
        nonlocal active
        start = len(errors)
        n.clear()
        seen.clear()
        active = None
        assert arm == "original" and p == {"scheduler": {"base": "unified_team"}}
        r = original(arm, s, k, t, p)
        for e in errors[start:]:
            e["case"] = k
        assert r["requests"] == sum(v for nm, v in n.items() if nm != "_balances")
        assert len(errors) - start == r["stale_values"] + r["after_revocation"]
        keep = "suite case passed requests prefetch m2_hits m1_hits m3_hits m4_hits published stale_values after_revocation audit_check_failed audited_deliveries failures".split()
        rows.append(
            dict(
                mode=mode,
                part=part,
                **{x: r[x] for x in keep},
                balances=n["_balances"],
                steps=active.runtime.step,
            )
        )
        for tool, count in n.items():
            if not tool.startswith("_"):
                counts.append(
                    dict(mode=mode, part=part, case=k, tool=tool, requests=count)
                )
        return r

    def launch(code, dest):
        if code == "edges":
            preserve.spot(dest, "preserve")
        else:
            check.run(code, "original", dest)

    guard = nullcontext()
    if mode != "base":
        from host29 import install

        guard = install(mode)
    with (
        patch.object(runner22, "adapt", lambda *a: nullcontext()),
        patch.object(final19, "main", launch),
        patch.object(
            preserve, "compare", lambda code, dest: check.run(code, "original", dest)
        ),
        patch.object(check.comp, "measure", one),
        patch.object(Access, "__init__", bind),
        patch.object(MCP, "tool", send),
        patch.object(DeliveryAudit, "_compare", note),
        guard,
    ):
        if part in MODULES:
            module = importlib.import_module(MODULES[part])
            with patch.object(module, "adapt", lambda *a: nullcontext()):
                module.run(mode, out)
        else:
            runner22.run(mode, part, out)
    write(out / "cases.csv", rows)
    write(out / "tools.csv", counts)
    write(
        out / "issues.csv",
        errors,
        "mode part case tool where kind turn step prior_turn prior_step".split(),
    )


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
