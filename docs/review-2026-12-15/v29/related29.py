"""Measure registered comparison arms on the same scripted lab tasks as v4."""

from trial29 import check, CORE, write, MCP
from exp_core.lab.selfcheck import scripted_agent
from unittest.mock import patch
from pathlib import Path
from collections import Counter
from tempfile import TemporaryDirectory
import sys


def run(mode, part, out, observe=None, policy=None):
    assert part in CORE
    comp = check.comp
    call = MCP.tool
    n = Counter()

    def send(m, name, args, control=False):
        r = call(m, name, args, control)
        if not control:
            n[args["name"] if name == "invoke" else name] += 1
        return r

    rows = []
    counts = []
    for suite, case, t in check.cases(part):
        if suite == "probe":
            continue
        n.clear()
        with (
            TemporaryDirectory() as root,
            patch.object(comp.runner, "generate", scripted_agent(t)),
            patch.object(MCP, "tool", check.guarded_call(send)),
            patch("builtins.print"),
        ):
            r = comp.runner.run_task(
                "lab",
                t["id"],
                "scripted-reference",
                mode,
                Path(root),
                policy=policy,
                case_id=t["id"],
                case_split="diagnostic",
                max_steps=comp.script_budget(t),
                seed=comp.SEED,
                lab_options=dict(audit=True, observe_reads=True, reuse_hint=True),
            )
        assert r["status"] == "completed", (case, r.get("error"))
        assert sum(n.values()) == r["mcp_requests"], (case, n, r["mcp_requests"])
        audit = comp.delivery_counts(r)
        assert audit["audit_measured"] and not audit["audit_check_failed"]
        assert not r.get("change_notifications") and not r.get("revision_checks")
        rows.append(
            dict(
                mode=mode,
                part=part,
                suite=suite,
                case=case,
                passed=int(r["task_success"]),
                requests=r["mcp_requests"],
                prefetch=r["prefetch_requests"],
                **{
                    m.lower() + "_hits": r["runtime"][m + "_hits"]
                    for m in ("M2", "M1", "M3", "M4")
                },
                published=r["publish_results_count"],
                **audit,
                failures="|".join(
                    c["check"] for c in r["oracle"]["checks"] if not c["ok"]
                ),
                balances=n["bank_get_balance"],
                exhausted=int(bool(r.get("budget_exhausted"))),
                searches=r["gateway_searches_host"] + r["gateway_searches_agent"],
                answer_hits=r["answer_cache_hits"],
            )
        )
        if observe is not None:
            observe(t, r)
        counts.extend(
            dict(mode=mode, part=part, case=case, tool=name, requests=count)
            for name, count in n.items()
        )
        write(out / "partial.csv", rows)
        print(case, rows[-1]["passed"], r["mcp_requests"], flush=True)
    write(out / "tools.csv", counts)
    write(out / "cases.csv", rows)


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
