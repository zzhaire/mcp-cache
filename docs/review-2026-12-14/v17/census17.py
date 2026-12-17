"""Count physical hits by operation, errors, distinct arguments and same-step repeats."""

from trial17 import (
    run,
    check,
    read,
    write,
    Path,
    sys,
    patch,
    Counter,
    ITEM,
    PRICE,
    STOCK,
)


def census(part, out):
    f = out / "census"
    paid = Counter()
    seen = set()
    frame = set()
    rows = []
    m = check.comp.runner.MCP
    raw = m.tool
    measure = check.comp.measure

    def wire(self, n, args, control=False):
        v = raw(self, n, args, control)
        if n == "lab_advance":
            frame.clear()
        if not control and n == "invoke" and args["name"] in (ITEM, PRICE, STOCK):
            name = args["name"]
            key = (name, args["arguments"]["sku"])
            paid[name, "total"] += 1
            paid[name, "repeat"] += int(key in seen)
            paid[name, "same_frame"] += int(key in frame)
            if v["ok"]:
                paid[name, "success"] += 1
            else:
                paid[name, v.get("error_code")] += 1
            seen.add(key)
            frame.add(key)
        return v

    def count(a, s, k, t, p):
        paid.clear()
        seen.clear()
        frame.clear()
        r = measure(a, s, k, t, p)
        if s != "probe":
            for n in (ITEM, PRICE, STOCK):
                rows.append(
                    dict(
                        suite=s,
                        case=k,
                        tool=n,
                        **{
                            q: paid[n, q]
                            for q in [
                                "total",
                                "success",
                                "unauthorized",
                                "rate_limited",
                                "repeat",
                                "same_frame",
                            ]
                        },
                    )
                )
        return r

    with patch.object(m, "tool", wire), patch.object(check.comp, "measure", count):
        run(part, "base", f)
    write(out / f"census-{part}.csv", rows)


if __name__ == "__main__":
    census(sys.argv[1], Path(sys.argv[2]))
