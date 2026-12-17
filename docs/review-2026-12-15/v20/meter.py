"""Wire-level audit, independent of model and harness controls."""

import sys, json
from pathlib import Path
from collections import Counter
from unittest.mock import patch
from trial16 import check, write
from final19 import main


def count(part, out):
    methods = check.comp.runner.MCP
    raw = methods.tool
    measure = check.comp.measure
    rows = []
    counts = Counter()
    seen = set()

    def wire(self, n, args, control=False):
        v = raw(self, n, args, control)
        if not control:
            name = args["name"] if n == "invoke" else n
            key = (name, json.dumps(args.get("arguments", {}), sort_keys=True))
            counts[name, "paid"] += 1
            counts[name, "repeat"] += key in seen
            counts[name, "failed"] += n == "invoke" and not v.get("ok")
            counts[name, "denied"] += v.get("error_code") == "unauthorized"
            seen.add(key)
        return v

    def case(a, s, k, t, p):
        counts.clear()
        seen.clear()
        r = measure(a, s, k, t, p)
        assert (
            sum(v for (n, key), v in counts.items() if key == "paid") == r["requests"]
        )
        if s != "probe":
            for n in sorted(set(n for n, key in counts)):
                rows.append(
                    dict(
                        part=part,
                        suite=s,
                        case=k,
                        tool=n,
                        **{
                            j: counts[n, j]
                            for j in ["paid", "repeat", "failed", "denied"]
                        },
                    )
                )
        return r

    with patch.object(methods, "tool", wire), patch.object(check.comp, "measure", case):
        main(part, out)
    write(out / f"meter-{part}.csv", rows)


if __name__ == "__main__":
    from policy import experiment

    with experiment("live" if sys.argv[3] == "." else sys.argv[3]):
        count(sys.argv[1], Path(sys.argv[2]) / sys.argv[3])
