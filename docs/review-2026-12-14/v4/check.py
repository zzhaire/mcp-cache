"""Host-only experiments using ordinary requests. No change subscription permitted."""

import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
OUTPUT = Path(os.getenv("CLIENT_TRIAL_OUTPUT", HERE))
sys.path.insert(0, str(HERE.parent / "v3"))
from experiment import agent, cases, comp
from mixed import fixture, SEEDS

ARMS = ("bare", "original", "repeat", "live", "precise", "no_pin")


def client_policy(arm):
    if arm in ("bare", "original", "repeat"):
        return comp.policy_for(arm)
    policy = json.loads(Path("configs/experiments/client-reuse.json").read_text())
    opts = policy["scheduler"]["overrides"]
    if arm == "live":
        opts["prefetch"] = {"enabled": False}
    elif arm == "no_pin":
        opts["ttl"]["client_only"]["public_static"] = []
    elif arm != "precise":
        raise ValueError(arm)
    return policy


def guarded_call(fn):
    def call(self, name, arguments, control=False):
        assert name != "lab_list_and_subscribe"
        value = fn(self, name, arguments, control)
        if name in ("lab_note", "lab_advance"):
            return {k: v for k, v in value.items() if k in ("now", "catalog_version")}
        return value

    return call


def run(part, arm, folder):
    policy = client_policy(arm)
    assert (
        not comp.runner.resolve_policy("bare" if arm == "bare" else "ours", policy)
        .get("scheduler", {})
        .get("invalidation", {})
        .get("change_feed")
    )
    popen = subprocess.Popen

    def launch(cmd, *a, **kw):
        assert "--change-fd" not in cmd and "--revision-fd" not in cmd
        if part == "mixed" and cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(HERE.parent / "v3" / "mixed.py"),
                "--serve-mixed",
                case.split("-")[-1],
                *cmd[3:],
            ]
        return popen(cmd, *a, **kw)

    items = (
        cases(part)
        if part != "mixed"
        else (("mixed", f"mixed-{s}", fixture(s)) for s in SEEDS)
    )
    folder.mkdir(exist_ok=True, parents=True)
    with (
        patch.object(comp, "scripted_agent", agent),
        patch.object(subprocess, "Popen", launch),
        patch.object(comp.runner.MCP, "tool", guarded_call(comp.runner.MCP.tool)),
        (folder / f"{part}-{arm}.csv").open("w") as f,
    ):
        for i, (suite, case, task) in enumerate(items):
            r = comp.measure(arm, suite, case, task, policy)
            assert r["notifications"] == r["header_checks"] == 0
            if not i:
                w = csv.DictWriter(f, fieldnames=list(r), lineterminator="\n")
                w.writeheader()
            w.writerow(r)
            f.flush()
            if not r["passed"]:
                print(
                    case,
                    r["failures"],
                    r["stale_values"],
                    r["after_revocation"],
                    flush=True,
                )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("part", choices=("checks", "mixed", "extra", "transfer"))
    p.add_argument("arm", choices=ARMS)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    run(args.part, args.arm, args.out)
