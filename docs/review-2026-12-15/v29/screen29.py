"""Fast offline screening only, via the original in-process LabWorld and original scripted agent.
Never used for actual request performance claims."""

import csv, sys, subprocess
from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
from collections import Counter
from types import SimpleNamespace
from trial29 import check, run, PARTS
from exp_core.adapters.server import Benchmark
from exp_core import runner
from exp_core.lab import harness


def screen(mode, part, out):
    measure = check.comp.measure
    current = None

    def invoke(m, n, args, control=False):
        t = current
        if not control:
            m.metrics["mcp_requests"] += 1
        if n == "benchmark_init":
            m.backend = Benchmark()
            with patch.object(
                harness, "load_tasks", return_value={t["id"]: deepcopy(t)}
            ):
                return m.backend.initialize(**args)
        world = m.backend.world
        if n == "lab_oracle":
            value = world.oracle(**args)
            value["world"] = dict(
                write_attempts=world.write_attempts,
                fault_hits=world.fault_hits,
                applied_events=world.applied_events,
                unapplied_events=len(world.events),
                now=world.now,
            )
            return value
        if n == "benchmark_close":
            if hasattr(world, "domain") and hasattr(world.domain, "close"):
                world.domain.close()
            return {}
        if n == "server_cache_stats":
            return {}
        return deepcopy(
            dict(
                lab_advance=world.advance,
                lab_note=world.note,
                invoke=world.invoke,
                lab_list_tools=world.catalog,
            )[n](**deepcopy(args))
        )

    def simulate(a, s, k, t, p):
        nonlocal current
        current = t
        orig_launch = subprocess.Popen

        def launch(cmd, *a, **kw):
            if "--port" not in cmd:
                return orig_launch(cmd, *a, **kw)
            return SimpleNamespace(terminate=lambda: None, wait=lambda **kw: None)

        with (
            patch.object(subprocess, "Popen", launch),
            patch.object(runner, "wait_server", lambda *args: None),
            patch.object(harness, "load_tasks", return_value={t["id"]: t}),
        ):
            return measure(a, s, k, t, p)

    # Replace just the RPC endpoint before installing the observer.
    with (
        patch.object(runner.MCP, "initialize", lambda m: None),
        patch.object(runner.MCP, "tool", invoke),
        patch.object(check.comp, "measure", simulate),
    ):
        run(mode, part, out)


if __name__ == "__main__":
    mode, part, folder = sys.argv[1:]
    screen(mode, part, Path(folder))
