from pathlib import Path
from collections import Counter
import sys, csv

HERE = Path(__file__).resolve().parent
PARTS = "checks extra transfer".split()


def read(path):
    with path.open(encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def rows(root, v, file="cases"):
    return [
        t
        for p in PARTS
        if (path := root / f"{v}-{p}/{file}.csv").exists()
        for t in read(path)
    ]


def stats(data):
    return {
        k: sum(int(r[k]) for r in data)
        for k in "passed requests stale_values after_revocation answer_hits exhausted".split()
    }


if __name__ == "__main__":
    root = Path(sys.argv[1])
    for v in "fastmcp catalog calls aligned live temporal guarded".split():
        a = rows(root, v, "partial")
        print(v, len(a), *stats(a).values())
        if len(a) == 90:
            b = rows(root, v, "details")
            print(
                "  hits,list,old-list,writes,login",
                *[
                    sum(int(r[f]) for r in b)
                    for f in "hits list_hits old_list writes login".split()
                ],
            )
            print(
                "  failures",
                Counter(
                    (int(t["stale_values"]) > 0, int(t["after_revocation"]) > 0)
                    for t in a
                    if not int(t["passed"])
                ),
            )
