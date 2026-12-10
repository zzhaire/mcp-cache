"""Audit complete-runner reference and trusting-simulator paths, without models.

The reference agent answers from delivered values; the trusting simulator uses
precomputed answers, so only its delivery audit and efficiency are measured.
Errors are recorded, not a policy rejection gate. Execution failures return 1.
"""
import argparse
import hashlib
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from exp_core.lab.evaluation import measure_reference, summarize
from exp_core.lab.harness import load_tasks
from exp_core.scheduler_policy import resolve
from exp_core.settings import DATA, RESULTS


def team(renew):
    policy = resolve("unified_team")
    policy["ttl"]["renew_reasked"] = renew
    policy["preset"] = f"unified_team(renew={renew})"
    return policy


POLICIES = {
    "bare": ("bare", None), "strong": ("strong", None),
    "unified": ("ours", "unified"), "team": ("ours", "unified_team"),
    "team_renew_all": ("ours", team(True)),
    "team_renew_never": ("ours", team(False)),
}


def job(args):
    task_id, label, path = args
    method, scheduler = POLICIES[label]
    try:
        if path == "reference":
            row = measure_reference(task_id, method, scheduler)
        else:
            from ours.sim import measure
            row = measure(task_id, method, scheduler)
        return {**row, "policy": label, "path": path}
    except Exception as error:
        return {"task": task_id, "policy": label, "path": path,
                "ok": False, "error": repr(error)[:400]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["dev", "heldout", "all"], default="all")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--policies", nargs="+", choices=POLICIES, default=list(POLICIES))
    parser.add_argument("--cases", nargs="+", help="explicit task IDs for diagnostic runs")
    parser.add_argument("--manifest", type=Path, help="case manifest, e.g. tune-guard-cases.json")
    parser.add_argument("--out", type=Path, default=RESULTS / "wording-eval-v2.json")
    args = parser.parse_args(argv)
    tasks = load_tasks()
    if args.cases:
        ids = sorted(set(args.cases))
    else:
        manifest = args.manifest or DATA / "wording-cases.json"
        cases = json.loads(manifest.read_text())["cases"]
        cases = [c for c in cases if args.split == "all" or c.get("split") == args.split]
        ids = sorted({c["task_id"] for c in cases} |
                     {c["source_case"] for c in cases if "source_case" in c})
    if not ids:
        parser.error("no cases selected")
    family = {i: tasks[i]["family"] for i in ids}
    jobs = [(i, p, path) for i in ids for p in args.policies for path in ("reference", "sim")]
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(job, jobs):
            rows.append(row)
            if len(rows) % 20 == 0 or len(rows) == len(jobs):
                print(f"completed {len(rows)}/{len(jobs)}", flush=True)
    grouped = defaultdict(list)
    for row in rows:
        grouped[(family[row["task"]], row["policy"], row["path"])].append(row)
    table = []
    for (fam, policy, path), group in sorted(grouped.items()):
        table.append({"family": fam, "policy": policy, "path": path, **summarize(group),
                      "requests": sum(r.get("requests") or 0 for r in group if r.get("ok"))})
    errors = [r for r in rows if not r.get("ok")]
    out = {"schema_version": 2, "guard_mode": "off", "split": args.split,
           "selection": "explicit_diagnostic" if args.cases else str(args.manifest or DATA / "wording-cases.json"),
           "policies": {p: {"method": POLICIES[p][0],
                            "scheduler": resolve(POLICIES[p][1]) if POLICIES[p][1] is not None else None}
                        for p in args.policies},
           "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
           "error_count": len(errors), "errors": errors, "table": table,
           "reference": [r for r in rows if r["path"] == "reference"],
           "sim": [r for r in rows if r["path"] == "sim"]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    for cell in table:
        print(json.dumps(cell, ensure_ascii=False))
    print(f"written: {args.out}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
