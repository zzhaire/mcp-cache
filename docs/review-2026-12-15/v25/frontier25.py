"""Offline necessary observation counts for this candidate family only.
Use hidden interventions for stress generation, never for choosing an online route."""

from twin25 import (
    replay,
    flatten,
    counts,
    trace,
    deepcopy,
    check,
    event,
    ITEM,
    LIST,
    ACCOUNTS,
    Path,
    sys,
    write,
)


def frontier(t, r, tool):
    before = flatten(r)
    positions = [i for i, (_, c) in enumerate(before) if c["name"] == tool]
    for n in range(len(positions), 0, -1):
        cut = positions[n - 1]
        used = set()
        for i, c in before[cut + 1 :]:
            if c["error"] or not (e := event(c["name"], c)):
                continue
            if str(e) in used:
                continue
            used.add(str(e))
            e["after_call"] = dict(tool=tool, nth=n)
            alt = deepcopy(t)
            alt.setdefault("events", []).append(e)
            try:
                w, changed = replay(alt)
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if (
                changed["answers"][i] == r["answers"][i]
                or changed["writes"] != r["writes"]
                or changed["fault_hits"] != r["fault_hits"]
            ):
                continue
            if trace(flatten(changed))[: cut + 1] != trace(before)[: cut + 1]:
                continue
            if not any(e.items() <= x.items() for x in w.applied_events):
                continue
            if changed["oracle"].get("overlay", {}).get("verdict") != "pass":
                continue
            if (
                w.oracle(r["answers"], changed["served"])
                .get("overlay", {})
                .get("verdict")
                != "fail"
            ):
                continue
            return n, e["kind"], i
    return 0, "", ""


def main(out):
    rows = []
    for part in ["checks", "extra"]:
        for suite, k, t in check.cases(part):
            if suite == "probe":
                continue
            _, r = replay(deepcopy(t))
            eligible = bool(
                t.get("overlay")
                and not t.get("parallel")
                and r["oracle"]["overlay"]["success"]
            )
            for name in (ITEM, LIST, ACCOUNTS):
                size = counts(r)[name]
                if not size:
                    continue
                n, e, j = frontier(t, r, name) if eligible else (0, "", "")
                rows.append(
                    dict(
                        case=k,
                        suite=suite,
                        tool=name,
                        original=size,
                        eligible=int(eligible),
                        required=n,
                        kind=e,
                        turn=j,
                    )
                )
    write(out / "frontier.csv", rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
