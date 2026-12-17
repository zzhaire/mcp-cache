"""AppWorld data changes + equivalence stress on the local Spotify implementation."""

from replay import Batch, LIB, ONE, ALBUM, check, write, Path, sys
from exp_core.lab.domains.appworld import AppWorldDomain
import random


def test(folder):
    t = next(t for _, k, t in check.cases("transfer") if "gain_pipeline" in k)
    env = AppWorldDomain(t)
    args = next(
        c["arguments"]
        for st in t["gold"][0]["steps"]
        for c in st
        if c["name"] == "auth_login"
    )
    env.login(**args)

    def live(calls):
        return [env.call(c["name"], c["arguments"]) for c in calls]

    parent = [dict(name=ALBUM, arguments={})]
    records = []
    for seed in range(50):
        rng = random.Random(seed + 731)
        albums = live(parent)
        a = next(x for x in albums[0] if 2 <= len(x["song_ids"]) <= 20)
        ids = list(a["song_ids"])
        rng.shuffle(ids)
        song = ids[0]
        attr = "play_count"
        before = env.call(ONE, dict(song_id=song))[attr]
        delta = rng.randint(1, 50)
        env.apply(
            dict(
                kind="add",
                app="spotify",
                model="Song",
                where=dict(id=song),
                field=attr,
                value=delta,
            )
        )
        for kind in ["pages", "album"]:
            b = Batch("both")
            if kind == "album":
                b.restore(parent, albums)
                calls = [dict(name=ONE, arguments=dict(song_id=s)) for s in ids]
            else:
                size = rng.choice([2, 3, 4])
                start = size * rng.randint(0, 5)
                calls = [
                    dict(name=LIB, arguments=dict(page_index=i))
                    for i in range(start, start + size * rng.randint(1, 2))
                ]
            queries = b.plan(calls)
            assert len(queries) < len(calls)
            actual, values, retry = b.restore(queries, live(queries))
            expected = live(calls)
            assert actual == calls and not retry and values == expected
            if kind == "album":
                assert values[0][attr] == before + delta
            records.append(
                dict(
                    round=seed,
                    kind=kind,
                    original=len(calls),
                    bulk=len(queries),
                    same=1,
                    changed=int(kind == "album"),
                )
            )
    write(folder / "appworld.csv", records)


if __name__ == "__main__":
    test(Path(sys.argv[1]))
