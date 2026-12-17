"""Offline accounting for the largest group. Never imported by the online planner."""

from causal23 import check, replay, deepcopy, flatten, Counter, write, json
from limits26 import NAMES
from pathlib import Path
import sys


def run(out):
    rows = []
    for s, k, t in check.cases("extra"):
        if s != "lab-team-dev":
            continue
        _, r = replay(deepcopy(t))
        groups = Counter()
        users = set()
        pub = set()
        for i, c in flatten(r):
            n = c["name"]
            if n in NAMES:
                groups[n] += 1
            elif n == "auth_login":
                users.add(c["arguments"]["app"])
            elif n.startswith("ref_"):
                pub.add((n, json.dumps(c["arguments"], sort_keys=True)))
            else:
                assert n in ("shop_place_order", "bank_transfer")
                groups["writes"] += 1
        groups.update(
            public_keys=len(pub), apps=len(users), catalog=r["catalog_requests"]
        )
        assert sum(groups.values()) == r["requests"]
        rows.append(
            dict(
                case=k,
                requests=r["requests"],
                **{
                    x: groups[x]
                    for x in sorted(
                        NAMES | {"writes", "public_keys", "apps", "catalog"}
                    )
                },
            )
        )
    write(out / "ledger.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
