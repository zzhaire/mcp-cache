"""Fresh, deterministic mixed read/update/revocation pressure on the real lab."""

import argparse
import copy
import csv
import random
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from experiment import comp

SEEDS = list(range(81280, 81288))


def fixture(seed):
    rng = random.Random(seed)
    t = copy.deepcopy(comp.harness.load_tasks()["lab-repeat-read"])
    t["id"] = f"mixed-{seed}"
    login = t["gold"][0]["steps"][0]
    t.update(turns=[], gold=[], events=[], expected={"answers": [], "write_log": []})
    balances = {"checking": 500, "savings": 1200}
    nth = 0
    for turn in range(6):
        question = (
            "Sign in to the bank as alice with password pw-alice. " if not turn else ""
        )
        question += "Read checking, savings, checking, savings in that order. Give the last observed balance of each."
        t["turns"].append(question)
        steps = [login] if not turn else []
        batch = []

        def change(kind, **data):
            t["events"].append(
                dict(
                    after_call={"tool": "bank_get_balance", "nth": nth},
                    kind=kind,
                    **data,
                )
            )

        observed = {}
        for i, key in enumerate(("checking", "savings") * 2):
            nth += 1
            batch.append(
                {"name": "bank_get_balance", "arguments": {"account": key}, "as": key}
            )
            observed[key] = balances[key]
            if i == 3 or rng.random() < 0.5:
                steps.append(batch)
                batch = []
            if i < 2 and rng.random() < 0.7:
                account = rng.choice(["checking", "savings"])
                for _ in range(rng.randint(1, 5)):
                    amount = rng.randint(1, 20)
                    change("deposit", account=account, amount=amount)
                    balances[account] += amount
            if i == 0 and turn in (1, 4):
                for _ in range(1 if turn == 1 else 32):
                    change("expire_session", app="bank")
        t["gold"].append(
            {
                "steps": steps,
                "answer": "checking {checking[balance]}, savings {savings[balance]}",
            }
        )
        t["expected"]["answers"].append(
            dict(
                turn=turn,
                contains=list(observed.values()),
                labels={str(v): k for k, v in observed.items()},
            )
        )
    return t


def main():
    if sys.argv[1:2] == ["--serve-mixed"]:
        from exp_core.adapters import server

        t = fixture(int(sys.argv[2]))
        del sys.argv[1:3]
        with patch.object(comp.harness, "load_tasks", return_value={t["id"]: t}):
            server.main()
        return
    p = argparse.ArgumentParser()
    p.add_argument("arm", choices=["bare", "original", "validated", "revision"])
    p.add_argument("out", type=Path)
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    popen = subprocess.Popen

    def launch(cmd, *a, **kw):
        if cmd[1:3] == ["-m", "exp_core.adapters.server"]:
            cmd = [
                cmd[0],
                str(Path(__file__).resolve()),
                "--serve-mixed",
                str(seed),
                *cmd[3:],
            ]
        return popen(cmd, *a, **kw)

    with (
        patch.object(subprocess, "Popen", launch),
        (args.out / f"mixed-{args.arm}.csv").open("w") as f,
    ):
        for i, seed in enumerate(SEEDS):
            task = fixture(seed)
            r = comp.measure(
                args.arm, "mixed", task["id"], task, comp.policy_for(args.arm)
            )
            if not i:
                w = csv.DictWriter(f, fieldnames=list(r), lineterminator="\n")
                w.writeheader()
            w.writerow(r)
            f.flush()
            print(
                seed,
                r["passed"],
                r["requests"],
                r["stale_values"],
                r["after_revocation"],
                r["failures"],
            )


if __name__ == "__main__":
    main()
