"""Cross-check all measured cases, send counts, and audit records before export."""

from stats30 import HERE, read, rows, stats, PARTS
from pathlib import Path
import csv, sys
from collections import Counter

VARIANTS = {
    "fastmcp": "FastMCP 默认配置",
    "calls": "FastMCP 仅工具结果",
    "catalog": "FastMCP 仅工具目录",
    "aligned": "Merchant 修复轮次与时钟",
    "live": "Merchant 再识别隐含实时查询",
    "temporal": "Merchant 再排除环境时间前缀",
    "guarded": "Merchant 额外过滤操作与追问（诊断）",
}


def write(dest, records):
    with dest.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(records)


def summary(v, label, data):
    s = stats(data)
    return dict(
        variant=v, label=label, n=len(data), **s, vs_bare=f"{s['requests']/3309-1:+.2%}"
    )


def build(root, dest):
    dest.mkdir(exist_ok=True, parents=True)
    baseline = read(HERE.parent / "comparison/baselines.csv")
    bare = {t["case"]: t["suite"] for t in baseline if t["arm"] == "bare"}
    assert len(bare) == 90
    old = read(HERE / "before/rw-cases.csv")
    before = [t for t in old if t["mode"] == "rw_merchant"]
    fast = {t["case"]: t for t in old if t["mode"] == "rw_fastmcp"}
    assert len(before) == len(fast) == 90
    selected = []
    tools = []
    cases = []
    events = []
    breakdown = []
    summaries = []
    diagnosis = []
    for v, label in VARIANTS.items():
        data = rows(root, v)
        assert len(data) == 90 and {t["case"]: t["suite"] for t in data} == bare
        wire = rows(root, v, "tools")
        bycase = Counter()
        for r in wire:
            bycase[r["case"]] += int(r["requests"])
        detail = {r["case"]: r for r in rows(root, v, "details")}
        assert len(detail) == 90
        turns = rows(root, v, "turns")
        pertool = rows(root, v, "bytool")
        if turns:
            assert len(turns) == sum(int(r["turns"]) for r in detail.values())
            assert sum(int(r["hit"]) for r in turns) == stats(data)["answer_hits"]
        for r in data:
            k = r["case"]
            assert bycase[k] == int(r["requests"])
            assert r["exhausted"] == r["audit_check_failed"] == "0"
            assert r["audit_measured"] == "True"
            r["paid"] = str(bycase[k])
            del r["balances"]
            if v == "fastmcp":
                assert all(fast[k][key] == r[key] for key in fast[k]), k
            if v in ("fastmcp", "temporal"):
                selected.append(r)
            cases.append(dict(variant=v, **r))
            diagnosis.append(
                dict(
                    variant=v,
                    **{
                        key: val
                        for key, val in detail[k].items()
                        if key != "model_calls"
                    },
                )
            )
        if v in ("fastmcp", "temporal"):
            tools.extend(wire)
        if v == "aligned":
            summaries.append(summary("original", "Merchant 修复前（历史）", before))
        summaries.append(summary(v, label, data))
        print(
            v,
            *stats(data).values(),
            sum(int(t["hit"]) * int(t["failed_answer"]) for t in turns),
        )
        events.extend(dict(variant=v, **t) for t in turns)
        breakdown.extend(dict(variant=v, **t) for t in pertool)
    for filename, records in [
        ("rw-cases", selected),
        ("rw-tools", tools),
        ("cases", cases),
        ("summary", summaries),
        ("turns", events),
        ("fastmcp-tools", breakdown),
        ("diagnostics", diagnosis),
    ]:
        write(dest / (filename + ".csv"), records)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
