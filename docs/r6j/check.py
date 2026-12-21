"""Recompute the paper point estimates from the published per-case rows."""
import csv
import json
import math
from pathlib import Path

D = Path(__file__).resolve().parent
if not __debug__:
    raise SystemExit("Disable Python optimization")


def rows(file):
    with (D / file).open(newline="") as stream:
        return list(csv.DictReader(stream))


def index(file):
    data = rows(file)
    values = {(r["arm"], r["case"]): r for r in data}
    assert len(values) == len(data)
    for r in data:
        assert int(r["inputs"]) + int(r["outputs"]) == int(r["total"])
    return values


def verify(data, summary, fields):
    for arm, row in summary.items():
        group = [r for (a, _), r in data.items() if a == arm]
        assert len(group) == int(row["n"])
        for src, dst in fields.items():
            assert sum(int(r[src]) for r in group) == int(row[dst]), (arm, src)


main = {r["arm"]: r for r in rows("main/comparison.csv")}
tasks = json.loads((D / "main/lock.json").read_text())["tasks"]
assert len(main) == 9 and len(tasks) == 294
common = {k:k for k in ("inputs","outputs","remote","total","asked")}
for prefix, score in [("reviewed","correct"), ("supplement","supplement_correct")]:
    data = index(f"main/{prefix}-verified.csv")
    assert set(data) == {(a,t) for a in main for t in tasks}
    verify(data, main, dict(common, correct=score))
    for r in rows(f"main/{prefix}-ci.csv"):
        ref, ours = main[r["arm"]], main["R6-J"]
        for k in ["total","remote","accuracy"]:
            v = (100*(int(ours[score])-int(ref[score]))/3607 if k=="accuracy"
                 else 100*(1-int(ours[k])/int(ref[k])))
            assert math.isclose(v,float(r[k]),abs_tol=1e-8)
            assert float(r[k+"_lo"]) <= v <= float(r[k+"_hi"])
print("4.2 OK: 294 cases x 9 arms including historical R2-E, both rubrics")
data = index("ablation/verified.csv")
jobs = json.loads((D/"ablation/lock.json").read_text())["jobs"]
assert len(data)==864 and set(data)=={(a,t) for t,a in jobs}
summary = {r["arm"]:r for r in rows("ablation/totals.csv") if not r["arm"].startswith("Ours-")}
assert len(summary)==12
verify(data,summary,dict(common,**{k:k for k in ("correct","supplement","reads","hits","remote_reads","reason")}))
for r in rows("figures/breakdown.csv"):
    z=summary[r["arm"]]
    assert int(z["inputs"])==int(r["input"]) and int(z["reason"])==int(r["reasoning"])
    assert int(z["outputs"])==int(r["reasoning"])+int(r["other"])
    if r["reads"]:
        assert int(z["hits"])==int(r["local"])
        assert int(z["reads"])==sum(int(r[k]) for k in ("forwarded","local","failed"))
        assert int(z["remote_reads"])==int(r["forwarded"])+int(r["extra"])
print("4.3 OK: 864 jobs, 12 configurations, token and read breakdowns")
