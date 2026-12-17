"""Offline price of combining separate service families, never a per-case routing rule."""

from pathlib import Path
import sys
from itertools import product
from report22 import read, save, ROOT, MAIN, tally


def frontier(root):
    rows = read(root / "cases.csv")
    trials = read(root / "playback.csv")

    def choose(m, *parts):
        return [
            r
            for r in rows
            if r["mode"] == m and r["part"] in parts and r["suite"] != "probe"
        ]

    def success(group, size):
        assert len(group) == size
        return tally(group, "passed") == size

    def live(m):
        return [
            x for x in trials if x["mode"] == m and not x["case"].startswith("end_")
        ]

    combos = []
    for lab, apps in product(
        ("ordered", "guarded", "bound"),
        ("ordered", "bound", "confirm", "retained", "dual"),
    ):
        a = choose(lab, "checks", "extra")
        b = choose(apps, "transfer")
        assert success(a, 72) and success(b, 18)
        lib = choose(apps, "collections", "twins")
        before = choose(apps, "win")[:4]
        old = (
            success(choose(lab, "edges"), 17)
            and success(lib, 13)
            and success(before, 4)
        )
        directory = success(choose(lab, "shock"), 10)
        now = live(apps)
        assert len(now) == 10
        correct = tally(now, "live_winner")
        combos.append(
            dict(
                lab=lab,
                transfer=apps,
                lab_requests=tally(a, "paid"),
                transfer_requests=tally(b, "paid"),
                cost=tally(a + b, "paid"),
                old34=int(old),
                shock10=int(directory),
                live10=correct,
                passes=int(old and directory and correct == 10),
            )
        )
    combos.sort(key=lambda c: c["cost"])
    assert min(x["cost"] for x in combos if x["passes"]) == 2445
    assert min(x["cost"] for x in combos if x["old34"]) == 2381
    assert min(x["cost"] for x in combos) == 2239
    for r in combos:
        if r["lab"] == r["transfer"]:
            assert r["cost"] == tally(choose(r["lab"], *MAIN), "paid")
    if root == ROOT:
        assert read(root / "frontier.csv") == [
            {k: str(v) for k, v in c.items()} for c in combos
        ]
    else:
        save(root / "frontier.csv", combos)
    print("Verified 15 whole-suite combinations.")


if __name__ == "__main__":
    frontier(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT)
