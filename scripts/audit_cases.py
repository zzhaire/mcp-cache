"""Check a case set for the defects that cost us results, not just for size.

``.venv/bin/python scripts/audit_cases.py --set main-v6``

Nothing here calls a model: every case's reference solution is replayed on the
lab server (``run_gold``), which is the same thing ``data/select_sets.py`` does
to decide eligibility - but the selector only reads ``oracle.success`` (did the
original task come out right), and the defects below hide in the rest of the
judgement.

What it reports, and why each one is here:

1. ``steps``      - a turn over ``TURN_CAP`` steps, or a first turn over the
                    set's own cap. The selector enforces both; this re-reads
                    them off the built tasks so a hand-edited set cannot slip
                    through.
2. ``reference``  - the reference solution does not finish the original task.
                    Such a case measures the benchmark, not the host.
3. ``added part`` - the overlay verdict of the *reference* run. ``fail`` means
                    the questions we add cannot be answered from the server's
                    own values; ``untested`` means a check never ran;
                    ``review`` means the judge could not bind a stated value
                    to an entity (2026-12-09), so the case yields no automatic
                    correctness number for any arm.
4. ``answers``    - how many answer checks the added part has. 0 means the
                    case states no value we check: ``refused_retry`` and
                    ``transient`` are built that way (their turns ask whether
                    a write went through, so the overlay checks the committed
                    writes and that the fault was reached, not an answer), and
                    anything else with 0 is a case that verifies nothing.
                    A very high count is the other end of the same problem:
                    one case then carries more asked values than 30 others
                    together.
5. ``stale``      - the host handed over a value the server no longer held, or
                    one a turn must not see. Zero is the only acceptable
                    number: it is the correctness floor the paper claims.
6. ``date``       - AppWorld tasks must open with the date (R8): "released
                    this year" has no answer without it.
7. ``pagination`` - a task whose answer sits past the first page of a listing
                    has to say so, or whether the model pages is a coin flip,
                    and the flip lands in the turn and token counts, not in
                    correctness (2026-12-10: of the 332.6k tokens by which the
                    no-cache baseline differed between two runs over four
                    shared cases, 296.7k came from one such task). Reported in
                    three buckets: the reference pages and the wording asks
                    about the whole collection (a count, a superlative, "the
                    rest" - paged by design); the reference pages and the
                    wording says nothing (look at it); and the reference
                    narrows the listing instead of paging, so a model that
                    does not narrow has to page - which is what
                    ``appworld-60d0b5b_2`` did. Tasks whose wording has been
                    fixed are listed in ``data.recon.appworld.PAGING`` and are
                    not flagged.
"""
import argparse
import collections
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data.recon.appworld import PAGING  # noqa: E402
from data.select_sets import (FIRST_TURN_CAP, MAIN_V4_FIRST_TURN_CAP,  # noqa: E402
                              MAIN_V6_FIRST_TURN_CAP, SEED, TURN_CAP, _method)
from exp_core.settings import DATA  # noqa: E402

# The scheduler the main table runs (configs/full-v6.json), for --reuse.
SCHEDULER = "unified_team"

FIRST_CAP = {"main-v4": MAIN_V4_FIRST_TURN_CAP, "smoke-v4": MAIN_V4_FIRST_TURN_CAP,
             "main-v6": MAIN_V6_FIRST_TURN_CAP, "smoke-v6": MAIN_V6_FIRST_TURN_CAP}
# Listing calls whose first page may not hold the answer. A task that reads one
# and asks for a particular record has to say how to narrow or page it.
# A listing answers one page at a time. Naming the tools that do (the first
# version of this check) misses the ones nobody thought of - phone__show_alarms
# pages too - so go by what the reference actually did: a gold call with
# page_index >= 1 means the first page was not enough.
DEEP = "page_index"
# Listings that page even when the reference never asks for a second page,
# because it narrows the query instead (60d0b5b_2 filters by status and the
# record lands on page 1). A model that does not narrow has to page.
PAGED = ("show_payment_requests", "show_transactions", "search_", "show_notifications",
         "show_alarms")
# Wording that asks about the whole collection - every record, a count, a
# superlative - which is its own instruction to walk the listing: those tasks
# are paged by design, not by accident.
#
# Looking instead for words that sound like narrowing ("approved", "status",
# "filter") does not work: 60d0b5b_2's own sentence says "they approved it",
# so that check passed the very task it was written for. A task whose wording
# has been fixed is listed in appworld.PAGING, which this check reads instead
# of guessing from keywords.
EVERY = ("all ", " all", "every", "in total", "the rest", "each ",
         "most ", "most-", "how many", "across", "unique")
_TASKS = None


def tasks():
    global _TASKS
    if _TASKS is None:
        from exp_core.lab.harness import load_tasks
        _TASKS = load_tasks()
    return _TASKS


def reuse(item):
    """``(case_id, row)``: the reference actions replayed with our own host.

    The reference run cannot go stale - it holds nothing, so every read comes
    from the server. Whether a case would *catch* a host that hands over a
    value the server no longer holds is a different question, and this answers
    it: the same actions, served by ``ours`` with the shadow reads on, which
    re-read each delivered value behind the host's back.

    ``from_cache`` 0 means our host reused nothing along the reference path:
    that case can show neither a saving nor a stale value, whatever an arm
    does on it.

    The scheduler matters, so this takes the one the main table runs
    (``unified_team``, frozen 2026-12-05) rather than the default. They differ
    on the lost-acknowledgement families: on ``recon-bfcl-173-lost_ack_keyed``
    the default scheduler books the flight twice (the retry comes out
    ``committed``, not ``replayed``) and fails the task, exactly as ``bare``
    does, while ``unified_team`` recognises the keyed retry. An ablation arm
    that drops the unified scheduler loses that, and it shows up as a wrong
    final state, not as a slower run.
    """
    case_id, task_id, family = item
    from exp_core import runner
    from exp_core.lab.harness import run_gold
    run = run_gold(tasks()[task_id],
                   runner.resolve_policy("ours", {"scheduler": SCHEDULER}),
                   seed=SEED, shadow_verify=True)
    delivery = run["delivery"]
    return case_id, {
        "from_cache": delivery["from_cache"],
        "delivered": delivery["delivered_reads"],
        "stale": delivery["stale"] + delivery["stale_references"],
        # run["stale_deliveries"] is the list of them, not a count.
        "stale_deliveries": len(run.get("stale_deliveries") or ()),
        "success": bool(run["oracle"]["success"])}


def replay(item):
    """``(case_id, row)``: the reference run of one case, judged."""
    case_id, task_id, family = item
    from exp_core import runner
    from exp_core.lab.harness import run_gold
    run = run_gold(tasks()[task_id], runner.resolve_policy(_method(family), None),
                   seed=SEED, shadow_verify=True)
    oracle, delivery = run["oracle"], run["delivery"]
    overlay = oracle.get("overlay") or {}
    checks = overlay.get("checks") or []
    return case_id, {
        "reference": bool(oracle["success"]),
        "added": overlay.get("verdict", "none"),
        "answers": sum(1 for c in checks if c["check"].startswith("answer ")),
        "stale": delivery["stale"] + delivery["stale_references"],
        "after_revocation": delivery["after_revocation"],
        "requests": run["requests"],
        "failed": [f'{c["check"]}: {str(c.get("got"))[:120]}'
                   for c in oracle["checks"] if not c["ok"]][:2]}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="audit_cases.py")
    parser.add_argument("--set", dest="name", default="main-v6")
    parser.add_argument("--workers", type=int,
                        default=min(8, os.cpu_count() or 1))
    parser.add_argument("--answers-high", type=int, default=40,
                        help="flag a case with more answer checks than this")
    parser.add_argument("--no-replay", action="store_true",
                        help="only the checks that read the built tasks")
    parser.add_argument("--reuse", action="store_true",
                        help="also replay every case with our own host, to see "
                             "which cases reuse anything at all and whether any "
                             "would hand over a stale value")
    args = parser.parse_args(argv)

    cases = json.loads((DATA / f"{args.name}-cases.json").read_text(
        encoding="utf-8"))["cases"]
    first_cap = FIRST_CAP.get(args.name, FIRST_TURN_CAP)
    print(f"{args.name}: {len(cases)} cases, "
          f"{len({(c['source_dataset'], c['source_task_id']) for c in cases})} source tasks; "
          f"caps: every turn <= {TURN_CAP}, first turn <= {first_cap}")

    problems = collections.defaultdict(list)
    for case in cases:
        task = tasks()[case["task_id"]]
        steps = [len(turn["steps"]) for turn in task["gold"]]
        if max(steps) > TURN_CAP:
            problems["steps: a turn over the cap"].append(
                f'{case["case_id"]} ({max(steps)} steps)')
        if steps[0] > first_cap:
            problems["steps: first turn over the cap"].append(
                f'{case["case_id"]} ({steps[0]} steps)')
        opening = task["turns"][0]
        if case.get("source_dataset") == "appworld" and "Today is " not in opening:
            problems["date: AppWorld task without the date (R8)"].append(case["case_id"])
        deepest = max((((c.get("arguments") or {}).get(DEEP) or 0)
                       for turn in task["gold"] for step in turn["steps"] for c in step
                       if isinstance((c.get("arguments") or {}).get(DEEP), int)),
                      default=0)
        names = [c["name"] for turn in task["gold"] for step in turn["steps"] for c in step]
        reads_paged = any(p in name for name in names for p in PAGED)
        if case.get("source_task_id") in PAGING or not (deepest >= 1 or reads_paged):
            pass
        elif deepest >= 1:
            # The first turn only: it is the benchmark's own instruction, where
            # a PAGING sentence lands. Reading the overlay's added turns too
            # would put cases of one source task in different buckets, since
            # each family words its follow-up differently.
            where = f'{case["case_id"]} (to page {deepest})'
            if any(word in task["turns"][0].lower() for word in EVERY):
                problems["pagination: the reference pages, and the wording asks about the "
                         "whole collection (paged by design)"].append(where)
            else:
                problems["pagination: the reference pages, and the wording does not say "
                         "the listing runs over pages"].append(where)
        else:
            problems["pagination: the reference narrows a paged listing instead of paging, "
                     "so a model that does not narrow has to page"].append(case["case_id"])

    rows = {}
    if not args.no_replay:
        todo = sorted({(c["case_id"], c["task_id"], c["scenario"]) for c in cases})
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            rows = dict(pool.map(replay, todo, chunksize=4))
        for case in cases:
            row = rows[case["case_id"]]
            if not row["reference"]:
                problems["reference: does not finish the original task"].append(
                    f'{case["case_id"]} ({"; ".join(row["failed"]) or "?"})')
            if row["added"] in ("fail", "untested"):
                problems[f'added part: the reference run is judged '
                         f'{row["added"]}'].append(case["case_id"])
            elif row["added"] == "review":
                # judge_answer could not bind the stated value to an entity
                # (2026-12-09): the case needs a person, so it carries no
                # automatic correctness number, for any arm.
                problems["added part: the reference run needs a person "
                         "(judged review)"].append(
                             f'{case["case_id"]} ({case["scenario"]})')
            if row["answers"] == 0:
                problems["answers: the added part checks no answer"].append(
                    f'{case["case_id"]} ({case["scenario"]})')
            elif row["answers"] > args.answers_high:
                problems["answers: one case carries very many checks"].append(
                    f'{case["case_id"]} ({row["answers"]})')
            if row["stale"]:
                problems["stale: a value the server no longer held"].append(
                    f'{case["case_id"]} ({row["stale"]})')
            if row["after_revocation"]:
                problems["stale: delivered after the sign-in was revoked"].append(
                    case["case_id"])

    mine = {}
    if args.reuse and not args.no_replay:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            mine = dict(pool.map(reuse, todo, chunksize=4))
        for case in cases:
            row = mine[case["case_id"]]
            if row["stale"] or row["stale_deliveries"]:
                # Expected here, and only here: renewing a value the user asks
                # about again (``ttl.renew_reasked``) is decided in
                # ``ours.publication.reasked``, which compares the new user
                # message against the question each held read was asked with.
                # A gold replay has no user message to compare, so the host
                # never learns the user said "check again" and keeps vouching
                # for the slow value. Live runs do publish the message - and
                # on these families both arms mostly fail anyway, because the
                # model has to notice the change itself (measured 2026-12-10:
                # bare 8 of 62, ours 2 of 74 on external_slow).
                problems["reuse: our host serves a value the server no longer "
                         "holds (no user message in a replay, so a re-ask "
                         "cannot renew it)"].append(
                             f'{case["case_id"]} ({row["stale"]} of '
                             f'{row["delivered"]} reads)')
            elif not row["success"]:
                # No stale value, so this is not about freshness: the host
                # changed which calls reached the server. Model-independent,
                # and the one real defect it found is the repeat-write hold.
                problems["reuse: the task stops coming out right under our "
                         "host, with no stale value involved"].append(
                             case["case_id"])
            if row["from_cache"] == 0:
                problems["reuse: our host reuses nothing along the reference "
                         "path (the case can show no saving either)"].append(
                             f'{case["case_id"]} ({case["scenario"]})')

    width = max(len(k) for k in problems) if problems else 0
    print()
    if not problems:
        print("no problem found")
    for key in sorted(problems):
        names = problems[key]
        print(f"{key:{width}}  {len(names)}")
        for name in names[:12]:
            print(f"    {name}")
        if len(names) > 12:
            print(f"    ... and {len(names) - 12} more")

    if rows:
        counts = collections.Counter(r["answers"] for r in rows.values())
        print(f"\nanswer checks per case: "
              f"{dict(sorted(counts.items()))}")
        print("added part verdicts: " + json.dumps(dict(
            collections.Counter(r["added"] for r in rows.values()).most_common())))
        print(f"reference passes: {sum(r['reference'] for r in rows.values())}/{len(rows)}; "
              f"added part pass: "
              f"{sum(r['added'] == 'pass' for r in rows.values())}/{len(rows)}; "
              f"stale: {sum(r['stale'] for r in rows.values())}")
    families = collections.Counter(c["scenario"] for c in cases)
    if mine:
        cached = [r["from_cache"] for r in mine.values()]
        served = sum(r["delivered"] for r in mine.values())
        print(f'reuse by our host: {sum(cached)} of {served} delivered reads came '
              f'from the cache, on {sum(1 for c in cached if c)} of {len(cached)} '
              f'cases; stale deliveries: '
              f'{sum(r["stale"] + r["stale_deliveries"] for r in mine.values())}')
    datasets = collections.Counter(c.get("source_dataset", "lab") for c in cases)
    stores = collections.Counter(s for c in cases for s in (c.get("stores") or []))
    print(f"\ndatasets: {dict(sorted(datasets.items()))}"
          f"\nfamilies: {dict(sorted(families.items()))}"
          f"\nstores (combo counts for all four): {dict(sorted(stores.items()))}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
