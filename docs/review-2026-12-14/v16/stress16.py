"""Pair the same original v15 scenarios with and without the exact expiry guard."""

from pathlib import Path
from collections import Counter
from unittest.mock import patch
import random, sys
from standalone import execute, bank, BANK, fixture, SEEDS, Access, write, h
from deadline import attach


def simulate(t, on):
    stats = Counter()
    init = Access.__init__
    invoke = h.Backend.invoke

    def register(self, *a, **kw):
        init(self, *a, **kw)
        if on:
            attach(self, stats)

    def wire(self, n, *a, **kw):
        r = invoke(self, n, *a, **kw)
        if n == "bank_get_balance" and r["ok"]:
            stats["live"] += 1
        if r.get("error_code") == "unauthorized":
            stats["denied"] += 1
        if n == "auth_login":
            stats["logins"] += 1
        return r

    with (
        patch.object(Access, "__init__", register),
        patch.object(h.Backend, "invoke", wire),
    ):
        r = execute(t)
    return {**r, **{k: stats[k] for k in ("expired", "live", "denied", "logins")}}


def task(m, seed):
    short = m.startswith("short_")
    kind = m.removeprefix("short_")
    if kind == "owners":
        t = bank("bank_mixed", seed)
        t["strict_ownership"] = False
    else:
        t = (bank if kind in BANK else fixture)(kind, seed)
    if short:
        rng = random.Random(seed)
        t["session_ttl_s"] = rng.choice([30, 60, 90, 120, 180, 270])
        t["turn_gap_s"] = rng.choice([0, 15, 60, 90])
    return t


def main(m, out):
    rows = []
    for seed in SEEDS:
        pair = []
        for on in (False, True):
            t = task(m, seed)
            r = simulate(t, on)
            pair.append(r)
            assert not r["stale_values"] and not r["after_revocation"]
            rows.append(dict(scenario=m, seed=seed, guard=int(on), **r))
        b, n = pair
        assert (
            b["requests"] - n["requests"] == n["expired"] == b["denied"] - n["denied"]
        )
        for k in ("passed", "logical", "live", "logins", "frames", "m2_hits"):
            assert b[k] == n[k], (seed, k, b, n)
    write(out / f"risk-{m}.csv", rows)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
