"""Why there is a 48-call gap on team reports. Independent diagnostic copies only."""

from pulse26 import check, replay, flatten, deepcopy, write, Path, sys
from causal23 import event
from stress16 import simulate, h
from unittest.mock import patch
from need24 import trace


def historical(t):
    gold = h.run_gold
    got = []

    def save(*args, **kw):
        r = gold(*args, **kw)
        got.append(r)
        return r

    with patch.object(h, "run_gold", save):
        simulate(deepcopy(t), True)
    return got[0]


def run(out):
    rows = []
    name = "shop_list_items"
    for s, k, t in check.cases("extra"):
        if s != "lab-team-dev":
            continue
        old = historical(t)
        _, base = replay(deepcopy(t))
        n = sum(c["name"] == name for _, c in flatten(old))
        ops = flatten(base)
        indices = [j for j, (_, c) in enumerate(ops) if c["name"] == name]
        assert len(indices) - n == base["requests"] - old["requests"]
        for nth in range(n + 1, len(indices) + 1):
            record = dict(
                case=k,
                nth=nth,
                original=len(indices),
                historical=n,
                v16=old["requests"],
                reference=base["requests"],
            )
            kind = ""
            for i, c in ops[indices[nth - 1] + 1 :]:
                e = event(c["name"], c)
                if not e:
                    continue
                e.update(after_call=dict(tool=name, nth=nth))
                alt = deepcopy(t)
                alt["events"] = [e]
                w, r = replay(alt)
                if (
                    r["oracle"]["overlay"]["verdict"] != "pass"
                    or r["answers"][i] == base["answers"][i]
                    or not w.applied_events
                ):
                    continue
                new = historical(alt)
                if not (
                    new["answers"] == old["answers"]
                    and trace(flatten(new)) == trace(flatten(old))
                    and new["requests"] == old["requests"]
                    and new["writes"] == old["writes"]
                    and new["final_state"] == old["final_state"]
                    and new["fault_hits"] == old["fault_hits"]
                ):
                    continue
                if (
                    w.oracle(new["answers"], r["served"])["overlay"]["verdict"]
                    != "fail"
                ):
                    continue
                kind = e["kind"]
                break
            rows.append(
                dict(
                    **record,
                    witness=int(bool(kind)),
                    event=kind,
                    turn=i if kind else "",
                )
            )
    write(out / "missing.csv", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
