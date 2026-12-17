from pathlib import Path
import csv, sys
from collections import Counter

CORE = "checks extra transfer".split()
PARTS = (
    CORE
    + "edges collections twins mixed shock cross reports rotate quote order revoke triad payment profile".split()
)


def read(f):
    with f.open() as s:
        return list(csv.DictReader(s))


def stats(folder, mode, verbose=False):
    rows = []
    errors = []
    for part in PARTS:
        base = folder / (mode + "-" + part)
        if not (base / "cases.csv").exists():
            continue
        rows.extend(read(base / "cases.csv"))
        errors.extend(read(base / "issues.csv"))
    for block, cond in [
        ("core", lambda r: r["part"] in CORE and r.get("suite") != "probe"),
        ("stress", lambda r: r["part"] not in CORE),
    ]:
        subset = [r for r in rows if cond(r)]
        cases = {r["case"] for r in subset}
        print(
            mode,
            block,
            len(subset),
            *[
                sum(int(r[f]) for r in subset)
                for f in "passed requests m2_hits published prefetch balances stale_values after_revocation".split()
            ],
        )
        if verbose:
            print(Counter((r["tool"], r["kind"]) for r in errors if r["case"] in cases))
            print(
                "fail",
                Counter(r["part"] for r in subset if r["passed"] == "0"),
                "otherwise",
                [
                    (r["case"], r["failures"][:32])
                    for r in subset
                    if r["passed"] == "0"
                    and int(r["stale_values"]) + int(r["after_revocation"]) == 0
                ][:12],
            )


if __name__ == "__main__":
    for mode in sys.argv[2:]:
        stats(Path(sys.argv[1]), mode, True)
