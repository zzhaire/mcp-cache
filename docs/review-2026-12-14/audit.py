"""Offline review of the 12 Dec smoke results. No remote calls or changes to inputs.
Run .venv/bin/python docs/review-2026-12-14/audit.py from the repository root.
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from exp_core.lab.harness import load_tasks
from exp_core.lab.judge import outcome
from exp_core.lab.table import prompt_tokens
from exp_core.lab.rejudge import rejudge

GROUPS = {"C1": "opencode", "C2": "claude", "C3": "codex-relay"}
MAIN = ["b0", "b0p", "b1_openai", "b3_gateway", "b4_merchant", "ours"]
ABL = ["cache_only_plain", "disclose_only_plain", "disclose_all", "no_m1", "no_m2", "no_m3", "no_m4"]
METRICS = {"T1180": "prompt_tokens", "R": "mcp_requests", "calls": "model_calls",
           "input": "input_tokens", "uncached": "uncached", "noncatalog": "noncatalog",
           "reads": "read_calls"}


def read(path):
    return json.loads(Path(path).read_text())


def write(path, rows):
    with path.open("w", newline="", encoding="utf-8") as dest:
        writer = csv.DictWriter(dest, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def manifest(name):
    return {r["case_id"]: (r["source_dataset"], r["source_task_id"])
            for r in read(f"data/{name}-cases.json")["cases"]}


def compare(group, a, b, arms, sources):
    x, y = arms[a], arms[b]
    ids = sorted(k for k in x if x[k]["clean"] and y[k]["clean"])
    row = dict(group=group, method=a, reference=b, paired=len(ids),
               clusters=len({sources[i] for i in ids}))
    for name, metric in METRICS.items():
        u, v = [x[i][metric] for i in ids], [y[i][metric] for i in ids]
        row[name + "_median_pct"] = round(100 * median(t / s - 1 for t, s in zip(u, v)), 3)
        row[name + "_pooled_pct"] = round(100 * (sum(u) / sum(v) - 1), 3)
    for name, metric in (("R", "mcp_requests"), ("catalog", "mcp_requests_catalog"),
                         ("T", "input_tokens"), ("calls", "model_calls")):
        row[name + "_ref"] = sum(y[i][metric] for i in ids)
        row[name + "_method"] = sum(x[i][metric] for i in ids)
    row["R_source_wins"] = sum(sum(x[i]["mcp_requests"]-y[i]["mcp_requests"]
                                   for i in ids if sources[i] == src) < 0
                               for src in {sources[i] for i in ids})
    return row


def run(dest, replay):
    dest.mkdir(parents=True, exist_ok=True)
    smoke, main, ablation = map(manifest, ("smoke-v6", "main-v6", "ablation"))
    for name, cases in (("main", main), ("ablation", ablation), ("smoke", smoke)):
        print(name, len(cases), len(set(cases.values())), Counter(x[0] for x in cases.values()),
              "shared with main (cases, sources)", len(main.keys() & cases.keys()),
              len(set(main.values()) & set(cases.values())))
    for root, method in (("base", "bare"), ("base", "strong"), ("shadow", "ours")):
        rows = [read(p) for p in sorted(Path("results").glob(f"team-{root}-haiku*/**/{method}/*.result.json"))]
        print("team", method, len(rows), len(set(r["code_sha256"] for r in rows)),
              [sum(r[k] for r in rows) for k in ("input_tokens", "model_calls", "mcp_requests")],
              [sum(r["oracle"]["overlay"][k] for r in rows) for k in ("answers_ok", "answers")])
    tasks = None if replay else load_tasks()
    cached = read(replay) if replay else None
    if cached is not None and any(r.get("scoring_version") != 2 for r in cached
                                  if r["verdict"] != "task_changed"):
        raise ValueError("Regenerate the replay with lab-rejudge v2.")
    summaries, pairs, checks = [], [], []
    for g, backend in GROUPS.items():
        root = Path("results") / f"smoke-paratera-{backend}-ds41"
        records = cached if cached is not None else rejudge(root, tasks)
        verdicts = {Path(v["result_file"]): v["verdict"] for v in records}
        arms = {label: {} for label in MAIN + ABL}
        for p in sorted(root.rglob("*.result.json")):
            label = p.relative_to(root).parts[0]
            r = read(p)
            k = r["case_id"]
            assert k in smoke and k not in arms[label]
            assert r["code_sha256"].startswith("a4846132") and r["suite_sha256"].startswith("275737ef")
            done = r["status"] == "completed"
            strict = verdicts[p] if done else "error"
            proxy = outcome(r.get("oracle"), r.get("stale_hits"), r.get("task_success"))["proxy_passed"] if done else 0
            r.update(strict=strict, proxy=proxy, clean=done and not r.get("budget_exhausted")
                     and prompt_tokens(r) is not None, uncached=r["input_tokens"]-r["cached_input_tokens"],
                     noncatalog=r["mcp_requests"]-r["mcp_requests_catalog"])
            arms[label][k] = r
            checks.append(dict(group=g, arm=label, case_id=k, dataset=smoke[k][0], source=smoke[k][1],
                               run_id=r["run_id"], status=r["status"], clean=int(r["clean"]),
                               v2_verdict=strict, original_success=r.get("task_success"), proxy=proxy, T1180=r["prompt_tokens"],
                               T=prompt_tokens(r), output_tokens=r.get("output_tokens"), calls=r["model_calls"], R=r["mcp_requests"],
                               catalog=r["mcp_requests_catalog"], reads=r["read_calls"],
                               repeat_proxy=r["avoidable_repeat_reads"]))
        for label, by_case in arms.items():
            assert set(by_case) == set(smoke)
            rows = list(by_case.values())
            tally = Counter(r["strict"] for r in rows)
            item = dict(group=g, arm=label, total=len(rows), errors=tally["error"],
                        truncated=sum(bool(r.get("budget_exhausted")) for r in rows),
                        usage_missing=sum(bool(r["usage_unknown_attempts"]) for r in rows),
                        proxy=sum(r["proxy"] for r in rows), strict=tally["pass"],
                        fail=tally["fail"], review=tally["review"], diverged=tally["diverged"],
                        task_changed=tally["task_changed"],
                        M2=sum(r["runtime"]["M2_hits"] for r in rows))
            for key in ("read_calls", "avoidable_repeat_reads", "necessary_repeat_reads",
                        "publish_events", "publish_bytes", "model_retries", "prefetch_requests"):
                name = "legacy_" + key if "read" in key else key
                item[name] = sum(r[key] for r in rows)
            summaries.append(item)
        for a in MAIN[1:] + ABL:
            pairs.append(compare(g, a, "b0" if a in MAIN else "ours", arms, smoke))
        for b in ("b0p", "b1_openai"):
            pairs.append(compare(g, "ours", b, arms, smoke))
        print(g, "min cached tokens", Counter(r["prompt_cache_floor_observed"]
                                               for a in arms.values() for r in a.values()))
        print("strict passes", Counter(k for a in arms.values() for k,r in a.items() if r["strict"]=="pass"))
    write(dest/"arms.csv", summaries)
    write(dest/"pairs.csv", pairs)
    write(dest/"runs.csv", checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE/"v2")
    parser.add_argument("--replay", type=Path, help="Optional JSON from lab-rejudge on the same three roots")
    args = parser.parse_args()
    run(args.out, args.replay)
