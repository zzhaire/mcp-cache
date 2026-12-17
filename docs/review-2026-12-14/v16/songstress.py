"""Local public AppWorld reads. Change underlying play count before each ordered comparison."""

import sys, random
from pathlib import Path
from types import SimpleNamespace
from collections import Counter
from exp_core.lab.domains.appworld import AppWorldDomain
from replay import check, write
from group import SearchBatch, ONE, MANY


def run(out):
    t = next(t for _, k, t in check.cases("transfer") if "gain_pipeline" in k)
    rows = []

    def lookup(calls):
        return [env.call(c["name"], c["arguments"]) for c in calls]

    for seed in range(100):
        if seed % 25 == 0:
            env = AppWorldDomain(t)
        rng = random.Random(89500 + seed)
        scenario = ("dense", "random", "reverse", "missing", "duplicate")[seed % 5]
        n = rng.randint(4, 8)
        first = rng.randint(1, 278)
        ids = (
            list(range(first, first + n))
            if scenario == "dense"
            else rng.sample(range(1, 301), n)
        )
        rng.shuffle(ids)
        calls = [dict(name=ONE, arguments=dict(song_id=i)) for i in ids]
        old = lookup(calls)
        state = SimpleNamespace(
            ready=True, off=False, titles={}, rank=True, stats=Counter()
        )
        if scenario != "dense":
            SearchBatch("both", state).restore(calls, old)
        env.apply(
            dict(
                kind="add",
                app="spotify",
                model="Song",
                where=dict(id=ids[0]),
                field="play_count",
                value=1,
            )
        )
        plan = SearchBatch("both", state)
        current = plan.plan(calls)
        results = lookup(current)
        if scenario in ("missing", "duplicate", "reverse"):
            assert len(current) == 1 and current[0]["name"] == MANY
            a = results[0]
            if scenario == "missing":
                a[:] = [x for x in a if x["song_id"] != ids[0]]
            if scenario == "duplicate":
                a[-1] = a[0]
            if scenario == "reverse":
                a.reverse()
        real, values, retry = plan.restore(current, results)
        used = len(current)
        if retry:
            assert retry == calls and not values
            again = plan.plan(retry)
            real, values, more = plan.restore(again, lookup(again))
            assert not more
            used += len(again)
        expected = lookup(calls)
        assert (
            real == calls
            and values == expected
            and values[0]["play_count"] == old[0]["play_count"] + 1
        )
        rows.append(
            dict(
                seed=89500 + seed,
                scenario=scenario,
                n=n,
                requests=used,
                miss=int(bool(retry)),
                same=1,
            )
        )
    write(out / "songs.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
