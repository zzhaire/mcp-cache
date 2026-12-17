"""Opt-in local Lab Host. Keeps each logical observation and the baseline clock intact."""

from collections import Counter
from unittest.mock import patch
import sys, subprocess
from pathlib import Path
from trial16 import local, check, write, read
from lab_host import host
from test19 import attempt
from stress17 import sample
from routes19 import fixture as bank_route
from pressure19 import fixture as binding, MODES


def compare(part, out):
    runner = check.comp.runner
    original = runner.run_task
    rows = []

    def task(*args, **kw):
        stats = Counter()
        raw = runner.MCP.tool

        def count(self, name, args, control=False):
            r = raw(self, name, args, control)
            if not control:
                stats["paid"] += 1
                if name == "invoke":
                    stats[args["name"]] += 1
                    if r.get("ok"):
                        stats["ok_" + args["name"]] += 1
            return r

        with host() as m, patch.object(runner.MCP, "tool", count):
            result = original(*args, **kw)
        assert stats["paid"] == result["mcp_requests"]
        rows.append(
            dict(
                paid=stats["paid"],
                ok_bank_get_balance=stats["ok_bank_get_balance"],
                bound=m["bound"],
                expired=m["expired"],
                logical=result["logical_tool_calls"],
            )
        )
        return result

    dest = out / "preserved"
    dest.mkdir(exist_ok=True)
    with (
        patch.object(runner, "run_task", task),
        patch.object(check, "client_policy", local.policy),
    ):
        check.run(part, "receipts", dest)
    rs = read(dest / f"{part}-receipts.csv")
    write(
        out / f"preserve-{part}.csv",
        [dict(**r, **extra) for r, extra in zip(rs, rows, strict=True)],
    )


def make(m):
    if m.startswith("bank-"):
        return bank_route(m.split("-")[1])
    if m.startswith("once-"):
        return binding(m[5:], 71300)
    if m == "shop-second":
        t = sample("list_trigger", 47100)
        t["id"] = "shop-second"
        t["events"][-1]["after_call"]["nth"] = 2
        stock = t["initial"]["shop"]["items"]["sku-pen"]["stock"]
        r = t["expected"]["answers"][0]
        r["contains"] = [stock if n == 31 else n for n in r["contains"]]
        r["labels"].pop("31")
        r["labels"][str(stock)] = "stock"
        return t
    return sample(m, 47100)


def spot(out, method):
    launch = subprocess.Popen
    selected = None

    def cases(part):
        nonlocal selected
        for m in [
            "shop-second",
            "bank-trigger",
            "between",
            "mid_revoke",
            "price",
            "stock",
            "list_trigger",
        ] + ["once-" + m for m in MODES]:
            selected = m
            t = make(m)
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
        if method == "v16":
            from trial16 import run

            run("edges", "strict", out / "baseline")
        else:
            (attempt if method == "once" else compare)("edges", out)


if __name__ == "__main__":
    if sys.argv[1] == "--fixture":
        from exp_core.adapters import server

        t = make(sys.argv[2])
        del sys.argv[1:3]
        with patch.object(check.comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
    elif sys.argv[1] in ("once", "preserve", "v16"):
        spot(Path(sys.argv[2]), sys.argv[1])
    else:
        compare(sys.argv[1], Path(sys.argv[2]))
