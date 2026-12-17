"""Offline cold-reference perturbations. Same public API contracts and visible prefix."""

from copy import deepcopy
from exp_core.lab.world import LabWorld
from certify import observed
import witness19, final19, sys
from pathlib import Path


def check(t, trace, k, s):
    baseline = LabWorld(t)
    values = []
    rows = []
    seen = set()
    for i, (n, a, v) in enumerate(trace):
        r = observed(baseline, n, a)
        values.append(r)
        if n != "invoke" or a["name"] not in ("ref_get_rate", "ref_list_currencies"):
            continue
        assert v["ok"] and r["value"] == v["value"]
        currency = a["arguments"].get("currency")
        alt = deepcopy(t)
        rates = alt["initial"]["ref"]["rates"]
        if currency is None:
            assert "NZD" not in rates
            rates["NZD"] = 1.42
        else:
            rates[currency] += 0.07
        changed = LabWorld(alt)
        assert baseline.contract() == changed.contract()
        witness = 0
        for j in range(i):
            action, args, _ = trace[j]
            if observed(changed, action, args) != values[j]:
                break
        else:
            other = observed(changed, n, a)
            witness = int(other["ok"] and other["value"] != r["value"])
        rows.append(
            dict(
                suite=s,
                case=k,
                tool=a["name"],
                ordinal=i,
                repeat=int(currency in seen),
                field=witness,
                revocation=0,
            )
        )
        seen.add(currency)
    return rows


if __name__ == "__main__":
    witness19.challenge = check
    witness19.attempt = final19.main
    witness19.gather(sys.argv[1], Path(sys.argv[2]) / "ref")
