"""Break down M2 hits and audited references by tool using a checked in-process replay."""

from collections import Counter
from unittest.mock import patch
from pathlib import Path
import sys
from screen29 import screen
from trial29 import CORE, check, write, DeliveryAudit
from exp_core.scheduler import Scheduler
from report29 import read


def attribute(root, dest):
    call = Scheduler.call
    reference = DeliveryAudit._compare
    cases = check.cases

    def original(part):
        for s, k, t in cases(part):
            if s != "probe":
                yield s, k, t

    def lookup(rt, name, *args, **opts):
        before = rt.stats["M2_hits"]
        value = call(rt, name, *args, **opts)
        if rt.stats["M2_hits"] > before:
            hits[name] += rt.stats["M2_hits"] - before
        return value

    def disclosure(a, name, arguments, value, where):
        audited[name] += 1
        if where == "reference":
            refs[name] += 1
        return reference(a, name, arguments, value, where)

    rows = []
    for mode in ("base", "guarded_single", "target_single", "narrow"):
        hits = Counter()
        refs = Counter()
        audited = Counter()
        wire = Counter()
        checked = []
        for part in CORE:
            raw = root / (mode + "-" + part)
            d = root / "attributes" / (mode + "-" + part)
            d.mkdir(exist_ok=True, parents=True)
            with (
                patch.object(Scheduler, "call", lookup),
                patch.object(DeliveryAudit, "_compare", disclosure),
                patch.object(check, "cases", original),
            ):
                screen(mode, part, d)
            real = [r for r in read(raw / "cases.csv") if r["suite"] != "probe"]
            assert read(d / "cases.csv") == real
            checked += real
            names = {r["case"] for r in real}
            for row in read(raw / "tools.csv"):
                if row["case"] in names:
                    wire[row["tool"]] += int(row["requests"])
        for counter, col in [
            (hits, "m2_hits"),
            (audited, "audited_deliveries"),
            (wire, "requests"),
        ]:
            assert sum(counter.values()) == sum(int(r[col]) for r in checked), (
                mode,
                col,
                sum(counter.values()),
                sum(int(r[col]) for r in checked),
            )
        assert len(checked) == 90
        for name in sorted(set(hits) | set(refs) | set(wire)):
            rows.append(
                dict(
                    mode=mode,
                    tool=name,
                    requests=wire[name],
                    m2_hits=hits[name],
                    audited_references=refs[name],
                )
            )
    write(dest / "attribution.csv", rows)


if __name__ == "__main__":
    attribute(Path(sys.argv[1]), Path(sys.argv[2]))
