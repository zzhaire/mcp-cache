"""Automatic tuning of the scheduler policy on dev cases (the RSI loop).

One round: from the current best policy, build every one-parameter neighbour
along the pre-registered axes below, check it against the policy schema,
estimate its cost on the dev cases with the model-free simulation
(``ours/sim.py``), and keep the best one if it is better. Stop when no
neighbour improves. Nothing is tuned on held-out cases; they are only scored
at the end.

Score of a policy = mean over cases of the mean of three ratios against the
no-cache run of the same case: model rounds, server requests, prompt bytes.
A policy that delivers a stale value or fails a run can be rejected with
``--guard-mode on`` (the guard rail). The main setting, ``--guard-mode off``,
ranks candidates by score alone, and what the guard would
have said is still checked and written to the journal and the report
(``unsafe`` / ``guard``), so the cost of the guard can be read off.

``--group family`` tunes one policy per case family as well as one for all;
the report says whether the per-family ones do better on held-out cases.

usage: python -m ours.autotune --cases data/lab-team-dev-cases.json \
           --heldout data/lab-team-heldout-cases.json --name team [--group family]
"""
import argparse
import copy
import json
from collections import defaultdict
from pathlib import Path

from exp_core.methods import policy_sha256
from exp_core.lab.evaluation import summarize
from exp_core.scheduler_policy import resolve, validate
from exp_core.settings import CONFIGS, RESULTS
from ours import sim
from ours.rsi_space import get_value, with_value

# The search space: every value a parameter may take. Safety locks (L0), what
# the paper fixes for all methods (retry limits) and the sign-in confirmation
# (session.confirm_sign_in, fixed by the starting experimental configuration) are
# not in it.
AXES = {
    "ttl.renew_reasked": [True, False, "recheck"],
    "ttl.slow": [12, 24, 48, 96],
    "prefetch.enabled": [True, False],
    "prefetch.max_per_decision": [1, 3, 6, 12],
    "prefetch.recall_max": [0, 1, 3, 12],
    "prefetch.follow": [False, True],
    "prefetch.skip_seen": [True, False],
    "prefetch.after_write": [False, True],
    "prefetch.pause_after": [0, 1, 2, 3],
    "prefetch.shadow_first": [False, True],
    "publish.focus": ["related", "question", "all"],
    "publish.match": ["v1", "v2"],
    "publish.order": ["recent", "hits"],
    "publish.max_items": [6, 12, 24],
    "publish.budget_bytes": [3072, 4096, 8192, 16384],
    # How long a remembered business refusal stays usable (in ttl.unit, steps
    # here). Added 2026-12-09 with the combined family: the window decides
    # whether a repeat two turns later is answered from the store or sent to
    # the server again, and 4 steps was short enough that M4 never fired on a
    # case where a read turn sits between the two write turns. L2 in
    # ours/scheduler.schema.json, so it was already inside the RSI space; this
    # only puts it among the axes the offline tuner walks.
    "recovery.failure_ttl": [4, 8, 16, 32],
    "publish.full_max_bytes": [512, 1024, 4096],
}
METRICS = ("rounds", "requests", "context_bytes")
MAX_ROUNDS = 10
EPSILON = 0.002


def neighbours(policy, seen):
    out = []
    for path, values in AXES.items():
        current = get_value(policy, path, None)
        for value in values:
            if value == current and type(value) is type(current):
                continue
            candidate = with_value(policy, path, value)
            candidate["preset"] = str(policy.get("preset", "custom")).rstrip("*") + "*"
            try:
                validate(candidate)
            except ValueError:
                continue
            digest = policy_sha256(candidate)
            if digest in seen:
                continue
            seen.add(digest)
            out.append((f"{path}={json.dumps(value)}", candidate))
    return out


def evaluate(policy, case_ids, bare, workers, enforce=True):
    rows = sim.measure_many(case_ids, "ours", policy, workers)
    # Simulator answers are precomputed, so they cannot establish correctness.
    bad = [r for r in rows if not r.get("ok") or r.get("stale") or
           r.get("after_revocation") or r.get("audit_check_failed")]
    ratios = [sum(r[m] / bare[r["task"]][m] for m in METRICS) / len(METRICS)
              for r in rows if r.get("ok")]
    return {"score": (sum(ratios) / len(ratios)
                      if ratios and all(r.get("ok") for r in rows) else float("inf")),
            "rejected": bool(bad) and enforce, "unsafe": bool(bad),
            "why": [f"{r['task']}: " + (r.get("error") or f"stale={r.get('stale')} "
                    f"revoked={r.get('after_revocation')} audit_failed={r.get('audit_check_failed')}") for r in bad],
            "audit_summary": summarize(rows), "observations": rows,
            "per_case": {r["task"]: {m: r[m] for m in METRICS} for r in rows if r.get("ok")}}


def guard_ok(policy, guard_ids, workers, cache):
    """No stale value where the server's data is changed from outside, and nothing
    handed over after the server dropped a sign-in."""
    if not guard_ids:
        return True, []
    digest = policy_sha256(policy)
    if digest not in cache:
        rows = sim.measure_many(guard_ids, "ours", policy, workers)
        bad = [r["task"] for r in rows if not r.get("ok") or r.get("stale")
               or r.get("after_revocation") or r.get("audit_check_failed")]
        cache[digest] = (not bad, bad, rows)
    return cache[digest][:2]


def summary(result, bare):
    out = {}
    for metric in METRICS:
        ours = sum(v[metric] for v in result["per_case"].values())
        base = sum(bare[t][metric] for t in result["per_case"])
        out[metric] = round(ours / base - 1, 4)
    return out


def search(start, case_ids, bare, workers, log, guard_ids=(), guard_cache=None,
           enforce=True):
    """Coordinate search. With ``enforce`` False the guard rail only reports:
    nothing is rejected, and the guard cases are checked for the policy picked
    in each round (``unsafe`` / ``guard_bad`` in the journal)."""
    guard_cache = {} if guard_cache is None else guard_cache
    best = copy.deepcopy(start)
    best_result = evaluate(best, case_ids, bare, workers, enforce)
    passed, bad = guard_ok(best, guard_ids, workers, guard_cache)
    if not passed:
        best_result["unsafe"], best_result["guard_bad"] = True, bad
        if enforce:
            best_result["rejected"], best_result["why"] = True, [f"guard: stale on {bad[:3]}"]
    seen = {policy_sha256(best)}
    journal = [{"round": 0, "change": "start", "score": best_result["score"],
                "vs_bare": summary(best_result, bare), "rejected": best_result["rejected"],
                "unsafe": best_result["unsafe"], "guard_bad": best_result.get("guard_bad", []),
                "audit_summary": best_result["audit_summary"],
                "policy": copy.deepcopy(best)}]
    log(f"  start        score {best_result['score']:.4f} {summary(best_result, bare)}"
        + ("  REJECTED " + str(best_result["why"]) if best_result["rejected"] else ""))
    for number in range(1, MAX_ROUNDS + 1):
        tried = []
        for label, candidate in neighbours(best, seen):
            result = evaluate(candidate, case_ids, bare, workers, enforce)
            tried.append((result["score"], label, candidate, result))
        # The guard is checked best first, and only until one candidate passes.
        for score, label, candidate, result in (sorted(tried, key=lambda t: t[0])
                                                if enforce else ()):
            if result["rejected"]:
                continue
            if score >= best_result["score"] - EPSILON and not best_result["rejected"]:
                break
            passed, bad = guard_ok(candidate, guard_ids, workers, guard_cache)
            if passed:
                break
            result["rejected"], result["why"] = True, [f"guard: stale on {bad[:3]}"]
        ok = [t for t in tried if not t[3]["rejected"]]
        journal.append({"round": number, "tried": [
            {"change": label, "score": round(score, 4), "rejected": result["rejected"],
             "unsafe": result["unsafe"], "why": result["why"],
             "audit_summary": result["audit_summary"]} for score, label, _, result in sorted(tried, key=lambda t: t[0])]})
        if not ok:
            break
        score, label, candidate, result = min(ok, key=lambda t: t[0])
        # A rejected start is replaced by the best acceptable neighbour.
        if score >= best_result["score"] - EPSILON and not best_result["rejected"]:
            log(f"  round {number}: {len(tried)} tried, none better (best {label} {score:.4f})")
            break
        if not enforce:
            passed, bad = guard_ok(candidate, guard_ids, workers, guard_cache)
            if not passed:
                result["unsafe"], result["guard_bad"] = True, bad
        best, best_result = candidate, result
        journal[-1]["picked"] = label
        journal[-1]["policy"] = copy.deepcopy(best)
        journal[-1]["score"] = round(score, 4)
        journal[-1]["unsafe"] = result["unsafe"]
        journal[-1]["guard_bad"] = result.get("guard_bad", [])
        journal[-1]["audit_summary"] = result["audit_summary"]
        journal[-1]["vs_bare"] = summary(result, bare)
        log(f"  round {number}: {len(tried)} tried -> {label}  score {score:.4f} "
            f"{summary(result, bare)}" + ("  UNSAFE " + str(result["why"] or
                                                           result.get("guard_bad", [])[:3])
                                          if result["unsafe"] else ""))
    return best, best_result, journal


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--heldout", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--start", default="unified")
    parser.add_argument("--group", choices=["all", "family"], default="all")
    parser.add_argument("--guard", type=Path,
                        help="outside-change cases to audit; rejection only with --guard-mode on")
    parser.add_argument("--guard-mode", choices=["on", "off"], default="off",
                        help="on: reject candidates that fail the guard rail (stale value, "
                             "execution/audit failure, revoked sign-in). off: rank by "
                             "score alone and only report what the guard rail would say")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)
    log = lambda text: print(text, flush=True)  # noqa: E731
    dev = json.loads(args.cases.read_text())["cases"]
    held = json.loads(args.heldout.read_text())["cases"] if args.heldout else []
    every = [c["case_id"] for c in dev + held]
    family = {c["case_id"]: c["scenario"] for c in dev + held}
    bare = {r["task"]: r for r in sim.measure_many(every, "bare", None, args.workers)}
    strong = {r["task"]: r for r in sim.measure_many(every, "strong", None, args.workers)}
    start = resolve(args.start)
    groups = {"all": [c["case_id"] for c in dev]}
    if args.group == "family":
        by = defaultdict(list)
        for c in dev:
            by[c["scenario"]].append(c["case_id"])
        groups.update(by)
    guard_ids = ([c["case_id"] for c in json.loads(args.guard.read_text())["cases"]]
                 if args.guard else [])
    guard_cache = {}
    out_dir = CONFIGS / "tuned"
    out_dir.mkdir(exist_ok=True)
    enforce = args.guard_mode == "on"
    report = {"start": args.start, "axes": AXES, "guard_cases": guard_ids,
              "guard_mode": args.guard_mode, "groups": {}}
    tuned = {}
    for group, ids in groups.items():
        log(f"[{group}] {len(ids)} dev cases")
        best, result, journal = search(start, ids, bare, args.workers, log,
                                       guard_ids, guard_cache, enforce)
        best["preset"] = f"tuned_{args.name}_{group}"
        validate(best)
        path = out_dir / f"{args.name}.{group}.json"
        path.write_text(json.dumps(best, ensure_ascii=False, indent=2) + "\n")
        changes = {p: get_value(best, p, None) for p in AXES
                   if get_value(best, p, None) != get_value(start, p, None)}
        tuned[group] = best
        passed, bad = guard_ok(best, guard_ids, args.workers, guard_cache)
        guard_rows = guard_cache.get(policy_sha256(best), (True, [], []))[2]
        report["groups"][group] = {"policy_file": str(path), "changes": changes,
                                   "guard": {"passed": passed and not result["unsafe"],
                                             "guard_cases_failed": bad,
                                             "dev_failed": result["why"] if result["unsafe"]
                                             else []},
                                   "dev_score": result["score"],
                                   "dev_audit": result["audit_summary"],
                                   "dev_observations": result["observations"],
                                   "guard_audit": summarize(guard_rows),
                                   "guard_observations": guard_rows,
                                   "dev_vs_bare": summary(result, bare), "journal": journal}
        log(f"  -> {changes}")
    if held:
        held_ids = [c["case_id"] for c in held]
        table = {}
        arms = {"start": lambda ids: evaluate(start, ids, bare, args.workers, enforce),
                "tuned(all)": lambda ids: evaluate(tuned["all"], ids, bare, args.workers,
                                                   enforce)}
        for label, run in arms.items():
            table[label] = run(held_ids)
        if args.group == "family":
            merged = {"per_case": {}, "rejected": False, "observations": []}
            for fam in sorted(set(family[i] for i in held_ids)):
                ids = [i for i in held_ids if family[i] == fam]
                part = evaluate(tuned.get(fam, tuned["all"]), ids, bare, args.workers,
                                enforce)
                merged["per_case"].update(part["per_case"])
                merged["observations"].extend(part["observations"])
                merged["rejected"] |= part["rejected"]
                merged["unsafe"] = merged.get("unsafe", False) or part["unsafe"]
            table["tuned(per family)"] = merged
        table["strong"] = {"per_case": {t: {m: strong[t][m] for m in METRICS}
                                        for t in held_ids}, "rejected": False,
                           "observations": [strong[t] for t in held_ids]}
        log("held-out cases, simulated, vs no cache:")
        report["heldout"] = {}
        for label, result in table.items():
            by_family = {}
            for fam in sorted(set(family[i] for i in held_ids)):
                part = {"per_case": {t: v for t, v in result["per_case"].items()
                                     if family[t] == fam}}
                by_family[fam] = summary(part, bare)
            report["heldout"][label] = {"all": summary(result, bare), "by_family": by_family,
                                        "audit_summary": summarize(result["observations"]),
                                        "observations": result["observations"],
                                        "rejected": result.get("rejected", False),
                                        "unsafe": result.get("unsafe", False)}
            log(f"  {label:18s} {summary(result, bare)}"
                + ("  REJECTED" if result.get("rejected") else
                   "  UNSAFE" if result.get("unsafe") else ""))
        # The climb curve: the policy each round picked on the dev cases, scored
        # on the held-out cases (never used to pick anything).
        report["curve"] = []
        strong_part = {"per_case": table["strong"]["per_case"]}
        for entry in report["groups"]["all"]["journal"]:
            if "policy" not in entry:
                continue
            result = evaluate(entry["policy"], held_ids, bare, args.workers, False)
            point = {"round": entry["round"], "change": entry.get("picked", entry.get("change")),
                     "dev_score": entry.get("score"), "heldout_vs_bare": summary(result, bare),
                     "heldout_vs_strong": {m: round(
                         sum(v[m] for v in result["per_case"].values())
                         / sum(strong_part["per_case"][t][m] for t in result["per_case"]) - 1, 4)
                         for m in METRICS},
                     "unsafe": result["unsafe"], "audit_summary": result["audit_summary"]}
            report["curve"].append(point)
            log(f"  curve round {point['round']} ({point['change']}): "
                f"vs bare {point['heldout_vs_bare']}  vs strong {point['heldout_vs_strong']}")
    (RESULTS / "autotune").mkdir(exist_ok=True)
    out = RESULTS / "autotune" / f"{args.name}.json"
    for group in report["groups"].values():
        for entry in group["journal"]:
            if "policy" in entry:
                entry["policy"] = policy_sha256(entry["policy"])
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    log(f"report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
