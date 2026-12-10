"""The case sets, chosen for efficiency (docs/main-set-draft.md, R1-R8):
``./run sets-select`` writes these files in ``data/``.

- ``main-cases.json``: the main table. Heldout source tasks only, and only the
  families where a host can fairly do work for the agent (R4): the value is not
  in front of the model (revisit after the history was compacted, handoff to
  another agent) or the sign-in changed (expired, revoked).
- ``appendix-cases.json``: the overhead and staleness check (R5, narrowed on
  2026-12-04). Values that somebody else changes, slowly or often
  (``APPENDIX``): nothing may be reused there, so they show what the method
  costs without reuse and that it does not hand over a stale value. From the
  main set's source tasks in pool order, at most ``APPENDIX_SOURCES`` per
  dataset, one case of each such family per source task; plus our own control
  with nothing to reuse. Other families (asking again, reading after a write,
  the catalog, faults on writes) are left out: they are not what the paper
  claims.
- ``smoke-cases.json``: the smoke suite, from the dev split only: two cases of
  each R4 family per dataset (from different source tasks where possible), and
  our own session relay and its control.
- ``ablation-cases.json`` (2026-12-08): what the main set's own families do not
  put to work, for the ablations that switch one store off (``ABLATION``):
  M1's invalidation (the catalog changes under the agent), M2's reuse across
  agents (pipeline, fan-out, sessions: switching M2 off costs 71-90% more
  requests there, against 24-30% on revisit and handoff), M3's reuse (a second
  task of one session signs in again) and M4's fault handling.
  ``rsi-smoke-cases.json`` and ``ablation-smoke-cases.json``: their smoke
  suites, from the dev split.
- ``main-v2-cases.json`` and ``smoke-v2-cases.json`` (2026-12-09): the balanced
  main table and its smoke suite. Every dataset gives the same number of cases
  of every store (``MAIN_V2``), so the main table itself carries the M1-M4
  ablations: the catalog changing under the agent (M1), a value one agent read
  and another needs - the RSI set's group families where the task has them
  (M2), the next task of the same session where a sign-in is used twice
  (M3), and a write the service refuses that two later agents ask for again
  (M4, ``refused_retry``: nothing commits, so the host replays the refusal
  without a request). Source tasks that put all four stores to work come first,
  the group-built ones ahead of the rest.
- ``rsi-cases.json`` (2026-12-07): the team set's pipeline, fan-out and
  sessions families on benchmark tasks, where the agent that needs a value is
  not the one that read it. The main set's source tasks in pool order, datasets
  taking turns, each one only if all three families are eligible on it and are
  built on groups of values asked for indirectly (``team: "groups"``, see
  data/recon/overlays.py), up to ``RSI_SOURCES``; every source task gives one
  case of each family. Like every rule here, it reads the task, not a result.

A rebuilt case (``data/recon``) is eligible when its reference solution
  - takes at most 16 steps in every turn, a comparability bound on task
    length (R2); the run's own budget comes from the reference solution
    (``max_steps: "reference"``, see exp_core/lab/budget.py), so this is no
    longer the cap a run would hit,
  - takes at most 10 steps in the first turn: turn 1 is the original task,
    with nothing to reuse yet, and a long one dilutes every saving (R2, decided
    2026-12-04),
  - and passes on the server without a cache; for a lost reply or request,
    where running without a cache applies the write twice by construction,
    under the fixed-rule baseline of equal capability (``strong``).
Heldout source tasks a real model ran on before the freeze (``TOUCHED``) are
left out (R3). The heldout source tasks are taken in the pool's hash order
(data/prepare.py), at most ``PER_DATASET`` per dataset, each one only if it has
an eligible R4 case (R6).

``order`` says in what order to run the cases so that a prefix is balanced
(R7): datasets take turns, and within a dataset the source tasks take turns,
each giving its cases ranked by ``sha256(seed:case_id)``. Statistics treat the
source task as the unit. The selector never reads a result of any method.
"""
import hashlib
import json
import os
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

from exp_core.settings import DATA

SEED = 20261116
DATASETS = ("appworld", "bfcl", "tau2")
MAIN = ("gain_revisit", "gain_handoff", "auth_expiry", "auth_revoked")
TURN_CAP = 16
FIRST_TURN_CAP = 10
PER_DATASET = 20
SMOKE_PER_MAIN_FAMILY = 2
APPENDIX = ("external_slow", "external_volatile")
APPENDIX_SOURCES = 8
# The RSI set (added 2026-12-07): the team set's multi-agent families
# (data/lab_team.py), rebuilt on benchmark tasks (data/recon/overlays.py). The
# agent that needs a value is not the one that read it, which is where the
# tuned host (unified_team) differs from the untuned one.
RSI = ("gain_pipeline", "gain_fanout", "gain_sessions")
RSI_SOURCES = 20
# The ablation set (added 2026-12-08): per store, the families that put it to
# work. M1: the tool catalog changes. M2: a value read by one agent is needed
# by another (pipeline, fan-out, sessions); chosen 2026-12-08 by switching each
# store off on the reference calls (scripts/store_use.py), where M2 costs
# +71-90% requests on these, +24-30% on revisit/handoff and +2-3% on asking
# again / reading after a write (the agent rereads those anyway). M1 costs
# 20-33% on every family, since the catalog is fetched every turn, so no family
# puts M2 to work alone; the ablation attributes by switching one store off.
# M3: a second task of one session. M4: a fault on a call (a transient error,
# a lost reply or request). From the main set's source tasks in pool order, at
# most ``ABLATION_SOURCES`` per dataset and store, one case per source task.
ABLATION = {"M1": ("catalog",),
            "M2": ("gain_pipeline", "gain_fanout", "gain_sessions"),
            "M3": ("gain_tasks",),
            "M4": ("transient", "lost_ack_keyed", "lost_request_keyed",
                   "lost_ack_unkeyed", "lost_request_unkeyed")}
ABLATION_SOURCES = 8
# The balanced main set (``main-v2``, added 2026-12-09). Every dataset gives
# the same number of cases of every store, so M1-M4 are equally represented and
# the ablations that switch one store off run on the main table itself. Which
# family stands for a store:
#   M1  the tool catalog changes under the agent (its entries go stale);
#   M2  a value one agent read is needed by another - the group families of
#       the RSI set where the task has groups of values asked for indirectly
#       (``team: "groups"``), else revisit and hand-off;
#   M3  the next task of the same session (``gain_tasks``): a sign-in is used a
#       second time, the only way a kept token saves a request. The sign-in
#       families of the old main table (expired, revoked) are *not* here: the
#       server's session is dead by then, so M3 never hits on them (a hit would
#       be a bug), and an ablation on them measures nothing. They stay in
#       ``main-cases.json`` and the appendix as the adverse check;
#   M4  a write the service refuses, asked for again by two later agents
#       (``refused_retry``): nothing commits, so the host answers the repeats
#       from M4 without a request and its block says it would fail again.
# Source tasks that put all four stores to work come first, and among those the
# ones carrying the group families (that is where a tuned host differs from an
# untuned one); the rest follow in the pool's own order, so that a store whose
# families a dataset covers less often still reaches the same count. A source
# task gives at most one case per store.
MAIN_V2 = {"M1": ("catalog",),
           "M2": RSI + ("gain_revisit", "gain_handoff"),
           "M3": ("gain_tasks",),
           "M4": ("refused_retry",)}
MAIN_V2_SOURCES = 16
SMOKE_V2_SOURCES = 2
# The combined main set (``main-v3``): this many ``combo`` source tasks per
# dataset, and this many in its smoke suite.
MAIN_V3_SOURCES = 16
SMOKE_V3_SOURCES = 2
# The dev set the offline tuner (``ours/autotune.py``) walks for the combined
# family. Nothing it touches is in ``main-v3``, which is heldout only.
TUNE_V3_SOURCES = 20
# Smoke suites of the RSI and ablation sets, dev split only: per dataset, this
# many cases of each RSI family, and of each ablated store.
SMOKE_PER_RSI_FAMILY = 1
SMOKE_PER_STORE = 2
# The five-family main set (``main-v4``, added 2026-12-09): one source task
# gives five cases, the combined one and one per store, with the same
# store -> family mapping as ``main-v2``. Only ``catalog`` puts M1 to work on
# its own, so five is the most a source task can give while the stores stay
# equally represented; a table of about 200 cases therefore has to come from
# source tasks, not from more families. That is what the wider first turn here
# is for: it admits four more AppWorld source tasks (first turns 11, 11, 11,
# 12), which is what carries the count from 165 to 210. It costs nothing in
# step budget (``max(16, 3 * 12 + 4) = 40``, under exp_core.lab.budget.CEILING)
# and, on the 25 clean cases of ``main-v3``, a longer first turn did not dilute
# the saving (corr -0.17 over first turns of 2-10 steps, which is why 12 and
# not more). Every other set keeps ``FIRST_TURN_CAP``.
MAIN_V4 = MAIN_V2
MAIN_V4_FIRST_TURN_CAP = 12
MAIN_V4_SOURCES = 14
SMOKE_V4_SOURCES = 2
# ``main-v5`` and ``smoke-v5`` (2026-12-10): one case per source task.
# v2-v4 filled the four stores' columns from the same ranked list of source
# tasks, so one source task gave four cases: ``smoke-v2``'s 24 cases stood on
# 6 source tasks. Cases built from one source task share its world and its
# reference solution, so they are not independent observations -- the effective
# sample size was 6, and six groups resampled with replacement give only 462
# distinct bootstrap samples, which is why an interval endpoint near zero said
# nothing. Here a source task is spent on one store only, so cases and source
# tasks are the same number and every case is its own observation.
# M4's switches fall into two groups and only one of them was ever fed.
# ``recovery.failure_index`` / ``failure_ages`` / ``failure_ttl`` remember a
# refusal, and ``refused_retry`` exercises them. ``recovery.unknown_write`` /
# ``auth`` / ``repeat_write`` / ``breaker`` are the retry and idempotency
# switches, and they only ever see an input from ``transient`` (the server is
# briefly unavailable) and the four ``lost_*`` families (``lost_request``: the
# call never reached the server, so nothing was applied; ``lost_ack``: it was
# applied and the reply was lost, so the caller cannot tell -- ``keyed`` when
# the contract declares an idempotency key, ``unkeyed`` when it does not and
# the write has to be reconciled by reading). v2-v4 mapped M4 to
# ``refused_retry`` alone, so on those sets ``M4_hits``, ``retries``,
# ``idempotent_retries`` and ``M4_repeat_holds`` were 0 in every case and that
# second group of switches could not be judged at all (2026-12-10).
MAIN_V5 = {**MAIN_V2,
           "M4": ("refused_retry", "transient",
                  "lost_ack_keyed", "lost_ack_unkeyed",
                  "lost_request_keyed", "lost_request_unkeyed")}
MAIN_V5_SOURCES = 12
SMOKE_V5_SOURCES = 2
# The 300-case main set (``main-v6`` / ``smoke-v6``, 2026-12-10). The table has
# to reach 300 cases, and the only two dials are cases per source task and
# source tasks. ``main-v4`` spent a source task on five cases (combo + one per
# store), so 300 cases would stand on 60 source tasks -- and the interval is
# bootstrapped over source tasks, so the five share a world, a reference
# solution and a step budget and count as one observation. Measured cost of
# that on 2026-12-10: dropping the five variants of one AppWorld source task
# moved the related work's mean token figure from +4.5% to -2.1%, i.e. one
# source task carried 4-5 points of the table because it voted five times.
# ``main-v5`` went the other way (one case per source task) and the pool then
# caps the table at ~115 cases. Three is the most independent shape that still
# reaches 300 from the frozen pool: a source task gives its ``combo`` case
# (where it has one, so the ablation keeps its within-case pairing) plus the
# stores with the fewest cases so far, and 100 source tasks give 300 cases.
# Two cases per task would be better still, but only 111 source tasks can give
# two (222 cases), so 300 is out of reach that way.
#
# Honest about what this does and does not buy: ``main-v5`` already stands on
# 100 source tasks, and only 101 of the pool can give three cases, so v6 does
# not raise n_eff over v5 - both are at the pool's ceiling. It raises it over
# ``main-v4`` (42), and it gives every cluster three observations instead of
# one. That matters because the noise that dominates a paired difference is
# per case: on 2026-12-10 the change in tokens tracked the change in rounds at
# R2 = 0.979, and which rounds the model happens to take is drawn per case, so
# averaging a source task's three cases cuts that part while the task-level
# part (one world, one reference solution) stays where it is.
#
# M4 reads ``MAIN_V5``'s six families, not ``refused_retry`` alone, so both
# groups of its switches get an input (see ``MAIN_V5`` above).
MAIN_V6 = {**MAIN_V2, "M4": MAIN_V5["M4"]}
MAIN_V6_FIRST_TURN_CAP = 14
MAIN_V6_PER_SOURCE = 3
MAIN_V6_SOURCES = 100
SMOKE_V6_SOURCES = 6
OUTPUTS = {name: DATA / f"{name}-cases.json"
           for name in ("main", "appendix", "smoke", "rsi", "ablation", "rsi-smoke",
                        "ablation-smoke", "main-v2", "smoke-v2",
                        "main-v3", "smoke-v3", "tune-v3", "main-v4", "smoke-v4",
                        "main-v5", "smoke-v5", "main-v6", "smoke-v6")}
# The store each family exercises.
STORES = {
    "catalog": "M1", "repeat_read": "M2", "write_then_read": "M2", "gain_handoff": "M2",
    "refused_retry": "M4",
    "gain_revisit": "M2", "gain_pipeline": "M2", "gain_fanout": "M2",
    "gain_sessions": "M2", "external_slow": "M2", "external_volatile": "M2",
    "auth_expiry": "M3", "auth_revoked": "M3", "gain_tasks": "M3", "transient": "M4",
    "lost_ack_keyed": "M4", "lost_request_keyed": "M4",
    "lost_ack_unkeyed": "M4", "lost_request_unkeyed": "M4",
    # ``combo`` puts all four to work in one case; see COMBO_STORES.
    "combo": "M1",
}
# The combined family (``combo``, added 2026-12-09) exercises every store in
# one conversation, so an ablation that switches one store off is paired on the
# main table itself instead of being read off a family of its own.
COMBO_STORES = ["M1", "M2", "M3", "M4"]
# Nothing is saved here by answering from a cache; answering from it is wrong.
ADVERSE = ("external_slow", "external_volatile", "auth_revoked")
# Heldout source tasks a real model ran on before the freeze (results/recon-real-pilot*,
# recon-real-163-fix, recon-gain-*): seen, so not held out any more.
TOUCHED = {
    "appworld": {"07b42fd_2", "e85d92a_1"},
    "bfcl": {"multi_turn_base_163"},
    "tau2": {"[mobile_data_issue]data_usage_exceeded|user_abroad_roaming_enabled_off"
             "[PERSONA:Easy]"},
}
# Our own cases in the smoke suite: (case_id, file, counts for the main table).
OWN = (("lab-gain-relay", "lab-gain-cases.json", True),
       ("lab-gain-control", "lab-gain-cases.json", False))


def _cases(name):
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8"))["cases"] if path.is_file() else []


def _rank(key):
    return hashlib.sha256(f"{SEED}:{key}".encode()).hexdigest()


def _method(family):
    return "strong" if family.startswith("lost_") else "bare"


_TASKS = None


def _tasks():
    global _TASKS
    if _TASKS is None:
        from exp_core.lab.harness import load_tasks
        _TASKS = load_tasks()
    return _TASKS


def _solvable(item):
    task_id, family = item
    from exp_core import runner
    from exp_core.lab.harness import run_gold
    run = run_gold(_tasks()[task_id], runner.resolve_policy(_method(family), None), seed=SEED)
    return task_id, bool(run["oracle"]["success"])


def _steps(task_id):
    return [len(turn["steps"]) for turn in _tasks()[task_id]["gold"]]


def repeats_a_write(task):
    """Does the reference have to commit one write (same tool, same arguments)
    more than once in a turn?

    Our own host holds such a repeat back once and tells the agent what was
    already done (``recovery.repeat_write = confirm_once`` in
    ``exp_core/scheduler.py``). That is deliberate - a model that restates the
    writes it already made should not apply them twice, and
    ``data/lab-heldout-cases.json`` tests it, by planning more calls than the
    expected write log so the hold is absorbed. A benchmark task that advances
    its state *by* repeating one write has no such slack: on AppWorld
    ``b119b1f_1`` ("keep going to the previous song until ...") the reference
    commits ``spotify__previous_song`` four times, ``bare`` commits four and
    passes, and our host commits two (2026-12-10). Those cases measure the
    hold, not reuse, so the main table leaves them out.
    """
    log = (task.get("expected") or {}).get("write_log") or []
    seen = Counter(json.dumps(w, sort_keys=True) for w in log)
    return any(n >= 2 for n in seen.values())


def _shares(total, available):
    """``{key: count}``: ``total`` split as equally as the pools allow.

    Everyone gets the same number; a pool that cannot give that many hands its
    shortfall to the others, and the last few go round in ``DATASETS`` order.
    With 100 source tasks over pools of 19 / 35 / 47 that is 19 / 35 / 46."""
    out = {key: 0 for key in available}
    left = min(total, sum(available.values()))
    while left > 0:
        hungry = [key for key in available if out[key] < available[key]]
        if not hungry:
            break
        per = left // len(hungry)
        if per == 0:
            for key in [k for k in DATASETS if k in hungry][:left]:
                out[key] += 1
            break
        for key in hungry:
            give = min(per, available[key] - out[key])
            out[key] += give
            left -= give
    return out


def _interleave(queues):
    out = []
    queues = [list(q) for q in queues]
    while any(queues):
        for queue in queues:
            if queue:
                out.append(queue.pop(0))
    return out


def select(workers=None):
    """``({"main": [...], "appendix": [...], "smoke": [...]}, stats)``."""
    manifest = json.loads((DATA / "manifest.json").read_text())
    cases = {d: _cases(f"recon-{d}-cases.json") for d in DATASETS}
    for dataset, items in cases.items():
        if not items:
            raise ValueError(f"recon-{dataset}-cases.json is missing: run ./run recon-build")
    steps = {c["task_id"]: _steps(c["task_id"]) for d in DATASETS for c in cases[d]}
    todo = sorted({(c["task_id"], c["scenario"]) for d in DATASETS for c in cases[d]
                   if max(steps[c["task_id"]]) <= TURN_CAP
                   and steps[c["task_id"]][0] <= max(FIRST_TURN_CAP,
                                                     MAIN_V4_FIRST_TURN_CAP,
                                                     MAIN_V6_FIRST_TURN_CAP)
                   and (c["split"] == "dev" or c["source_task_id"] not in TOUCHED[d])})
    with ProcessPoolExecutor(max_workers=workers or min(8, os.cpu_count() or 1)) as pool:
        solvable = dict(pool.map(_solvable, todo, chunksize=4))
    excluded = Counter()

    def eligible(c, first_cap=FIRST_TURN_CAP):
        """``first_cap`` is the set's own first-turn cap: every set uses
        ``FIRST_TURN_CAP``, ``main-v4`` its own wider one."""
        s = steps[c["task_id"]]
        if max(s) > TURN_CAP:
            excluded[(c["split"], f"over {TURN_CAP} steps in a turn")] += 1
        elif s[0] > first_cap:
            excluded[(c["split"], f"turn 1 over {first_cap} steps")] += 1
        elif not solvable.get(c["task_id"]):
            excluded[(c["split"], "reference fails without a cache")] += 1
        else:
            return True
        return False

    def entry(c, dataset):
        family = c["scenario"]
        return {"case_id": c["case_id"], "dataset": "lab", "task_id": c["task_id"],
                "scenario": family, "split": c["split"], "augmented": False,
                "augmentation": None, "source_dataset": dataset,
                "source_task_id": c["source_task_id"],
                "main": family in MAIN or family in RSI or family == "combo",
                "stores": COMBO_STORES if family == "combo" else [STORES[family]],
                "adverse": family in ADVERSE,
                "solvable_under": _method(family)}

    # Main set and appendix: heldout source tasks in pool order.
    main_q, appendix_q, sources, rsi_q, ablation_q = [], [], {}, [], []
    for d in DATASETS:
        by_source = defaultdict(list)
        for c in cases[d]:
            if c["split"] == "heldout":
                by_source[c["source_task_id"]].append(c)
        picked = []
        for source in manifest["datasets"][d]["heldout"]:
            if source in TOUCHED[d]:
                continue
            good = [c for c in by_source.get(source, []) if eligible(c)]
            if any(c["scenario"] in MAIN for c in good):
                picked.append(good)
            if len(picked) == PER_DATASET:
                break
        sources[d] = [good[0]["source_task_id"] for good in picked]
        main_q.append(_interleave(
            sorted((entry(c, d) for c in good if c["scenario"] in MAIN),
                   key=lambda e: _rank(e["case_id"]))
            for good in picked))
        lists = []
        for good in picked:
            ranked = sorted((c for c in good if c["scenario"] in APPENDIX),
                            key=lambda c: _rank(c["case_id"]))
            one = [next(c for c in ranked if c["scenario"] == f)
                   for f in APPENDIX if any(c["scenario"] == f for c in ranked)]
            if one:
                lists.append([entry(c, d) for c in one])
            if len(lists) == APPENDIX_SOURCES:
                break
        appendix_q.append(_interleave(lists))
        # RSI set: the main set's source tasks in pool order, each only if all
        # three families are eligible on it, so the families share their sources.
        rsi_q.append([[entry(c, d) for c in sorted(
            (c for c in good if c["scenario"] in RSI), key=lambda c: _rank(c["case_id"]))]
            for good in picked
            if {c["scenario"] for c in good
                if _tasks()[c["task_id"]].get("team") == "groups"} >= set(RSI)])
        # Ablation set: per store, one case of its families per source task
        # (ranked, so the fault kinds spread over the source tasks).
        for store, families in ABLATION.items():
            got = []
            for good in picked:
                ranked = sorted((c for c in good if c["scenario"] in families),
                                key=lambda c: _rank(c["case_id"]))
                if ranked:
                    got.append(entry(ranked[0], d))
                if len(got) == ABLATION_SOURCES:
                    break
            ablation_q.append(got)

    # Smoke suite: dev source tasks.
    smoke = []

    def dev_pool(d, family):
        return sorted((c for c in cases[d] if c["split"] == "dev"
                       and c["scenario"] == family and eligible(c)),
                      key=lambda c: _rank(c["case_id"]))

    for d in DATASETS:
        for family in MAIN:
            used, got = set(), []
            for c in dev_pool(d, family):
                if c["source_task_id"] not in used:
                    got.append(c)
                    used.add(c["source_task_id"])
                if len(got) == SMOKE_PER_MAIN_FAMILY:
                    break
            smoke += [entry(c, d) for c in got]
    own = {}
    for case_id, name, main in OWN:
        c = next(c for c in _cases(name) if c["case_id"] == case_id)
        own[case_id] = {**c, "main": main, "source_dataset": "lab", "source_task_id": case_id}
    smoke += list(own.values())
    # The RSI set's and the ablation set's smoke suites, dev split only.
    rsi_smoke, ablation_smoke = [], []
    for d in DATASETS:
        for family in RSI:
            rsi_smoke += [entry(c, d) for c in dev_pool(d, family)
                          if _tasks()[c["task_id"]].get("team") == "groups"][:SMOKE_PER_RSI_FAMILY]
        for families in ABLATION.values():
            used, got = set(), []
            for c in sorted((c for f in families for c in dev_pool(d, f)),
                            key=lambda c: _rank(c["case_id"])):
                if c["source_task_id"] not in used:
                    got.append(c)
                    used.add(c["source_task_id"])
                if len(got) == SMOKE_PER_STORE:
                    break
            ablation_smoke += [entry(c, d) for c in got]
    # The balanced main set (``main-v2``) and its smoke suite: every source
    # task gives one case of every store, so M1-M4 are equally represented.
    def store_cases(good, stores=None, pools=False):
        """``(built on groups, {store: one case})`` for this source task; a
        store is missing when no eligible case on it puts that store to work.

        ``stores`` is the store -> families map to read, ``MAIN_V2`` by
        default. With ``pools`` the value is every eligible case of that store
        instead, best first, so a caller that balances families can pick among
        them rather than always taking the best-ranked one (``main-v5``)."""
        stores = stores or MAIN_V2
        on_groups = {c["scenario"] for c in good
                     if _tasks()[c["task_id"]].get("team") == "groups"} >= set(RSI)
        out = {}
        for store, families in stores.items():
            pool = sorted((c for c in good if c["scenario"] in families),
                          key=lambda c: _rank(c["case_id"]))
            if store == "M2" and on_groups:
                # Where the task has groups of values asked for indirectly, M2
                # is put to work by the family that hands them to another agent.
                pool = [c for c in pool if c["scenario"] in RSI] or pool
            if pool:
                out[store] = pool if pools else pool[0]
        return on_groups, out

    def v2_candidates(d, split, stores=None, pools=False):
        """``[(built on groups, {store: case})]`` for this dataset's source
        tasks: the ones that put every store to work first (the group-built
        ones ahead of the rest), then those that cover only some stores, in
        the pool's order. One source task gives at most one case per store.
        ``stores`` and ``pools`` are handed to ``store_cases``."""
        stores = stores or MAIN_V2
        by_source = defaultdict(list)
        for c in cases[d]:
            if c["split"] == split and (split == "dev"
                                        or c["source_task_id"] not in TOUCHED[d]):
                by_source[c["source_task_id"]].append(c)
        ranked = []
        for source in manifest["datasets"][d][split]:
            good = [c for c in by_source.get(source, []) if eligible(c)]
            on_groups, chosen = (store_cases(good, stores, pools) if good
                                 else (False, {}))
            if chosen:
                ranked.append((len(chosen) == len(stores), on_groups, chosen))
        return [(on_groups, chosen) for rank in (
            (True, True), (True, False), (False, True), (False, False))
            for full, on_groups, chosen in ranked if (full, on_groups) == rank]

    v2_q, v2_smoke_q, v2_sources = [], [], {}
    for split, limit, queue in (("heldout", MAIN_V2_SOURCES, v2_q),
                                ("dev", SMOKE_V2_SOURCES, v2_smoke_q)):
        found = {d: v2_candidates(d, split) for d in DATASETS}
        # Every dataset gives the same number of cases of every store, so the
        # set is balanced over the datasets as well as over the stores. Where a
        # dataset has fewer source tasks that put a store to work, that store's
        # count sets the number for everyone.
        cap = min([limit] + [sum(1 for _, chosen in found[d] if store in chosen)
                             for d in DATASETS for store in MAIN_V2])
        for d in DATASETS:
            columns, used = [], []
            for store in MAIN_V2:
                column = [chosen[store] for _, chosen in found[d] if store in chosen][:cap]
                columns.append([{**entry(c, d), "main": True} for c in column])
                used += [c["source_task_id"] for c in column]
            if split == "heldout":
                v2_sources[d] = {
                    "sources": sorted(set(used)),
                    "all_four": sum(1 for _, chosen in found[d]
                                    if len(chosen) == len(MAIN_V2)),
                    "on_groups": sum(1 for on_groups, _ in found[d] if on_groups)}
            # Stores take turns, and within a store the source tasks do, so a
            # prefix is balanced over both (R7).
            queue.append(_interleave(columns))
    # The combined main set (``main-v3``) and its smoke suite: every case is a
    # ``combo`` case, so each one puts all four stores to work and switching one
    # store off is measured on the main table itself, case by case. Datasets
    # give the same number of source tasks, in the pool's own order.
    v3_q, v3_smoke_q, v3_tune_q = [], [], []
    # The tuning set is not a reported table, so it is not balanced over the
    # datasets: the tuner is model-free and more dev cases cost nothing, while
    # capping every dataset to the smallest one would throw most of them away.
    for split, limit, queue, balanced in (
            ("heldout", MAIN_V3_SOURCES, v3_q, True),
            ("dev", SMOKE_V3_SOURCES, v3_smoke_q, True),
            ("dev", TUNE_V3_SOURCES, v3_tune_q, False)):
        found = {}
        for d in DATASETS:
            pool = [c for c in cases[d]
                    if c["scenario"] == "combo" and c["split"] == split
                    and (split == "dev" or c["source_task_id"] not in TOUCHED[d])
                    and eligible(c)]
            order = {s: i for i, s in enumerate(manifest["datasets"][d][split])}
            found[d] = sorted(pool, key=lambda c: order.get(c["source_task_id"], 1 << 30))
        for d in DATASETS:
            cap = min([limit] + ([len(found[x]) for x in DATASETS] if balanced else []))
            queue.append([{**entry(c, d), "main": True} for c in found[d][:cap]])

    # The five-family main set (``main-v4``) and its smoke suite: a source task
    # gives the combined case and one case per store, so the stores stay equal
    # and the table grows with source tasks instead of with families.
    def v4_rows(d, split):
        """``[[combo, M1, M2, M3, M4], ...]`` per source task, in the pool's
        order. A source task that cannot give all five is skipped: that is what
        keeps the stores equal without a count of its own."""
        by_source = defaultdict(list)
        for c in cases[d]:
            if c["split"] == split and (split == "dev"
                                        or c["source_task_id"] not in TOUCHED[d]):
                by_source[c["source_task_id"]].append(c)
        rows = []
        for source in manifest["datasets"][d][split]:
            good = [c for c in by_source.get(source, [])
                    if eligible(c, MAIN_V4_FIRST_TURN_CAP)]
            combo = [c for c in good if c["scenario"] == "combo"]
            _, chosen = store_cases(good) if good else (False, {})
            if combo and len(chosen) == len(MAIN_V4):
                rows.append([combo[0], *(chosen[store] for store in MAIN_V4)])
        return rows

    v4_q, v4_smoke_q = [], []
    for split, limit, queue in (("heldout", MAIN_V4_SOURCES, v4_q),
                                ("dev", SMOKE_V4_SOURCES, v4_smoke_q)):
        found = {d: v4_rows(d, split) for d in DATASETS}
        # Every dataset gives the same number of source tasks (R7).
        cap = min([limit] + [len(found[d]) for d in DATASETS])
        for d in DATASETS:
            # The five take turns within a source task and the source tasks take
            # turns, so a prefix is balanced over the families as well.
            queue.append([{**entry(c, d), "main": True}
                          for c in _interleave(list(zip(*found[d][:cap])))]
                         if cap else [])

    # ``main-v6`` / ``smoke-v6``: three cases per source task - the combo case
    # where the task has one, then the stores with the fewest cases so far.
    def v6_candidates(d, split):
        """``[(has combo, on groups, combo case, {store: [case]})]`` for this
        dataset's source tasks: the ones with a combo case first (that is what
        keeps the ablation paired within a case), among those the group-built
        ones, then the pool's own order. A source task that cannot give
        ``MAIN_V6_PER_SOURCE`` distinct slots is skipped."""
        by_source = defaultdict(list)
        for c in cases[d]:
            if c["split"] == split and (split == "dev"
                                        or c["source_task_id"] not in TOUCHED[d]):
                by_source[c["source_task_id"]].append(c)
        ranked = []
        for source in manifest["datasets"][d][split]:
            good = [c for c in by_source.get(source, [])
                    if eligible(c, MAIN_V6_FIRST_TURN_CAP)]
            if not good:
                continue
            if any(repeats_a_write(_tasks()[c["task_id"]]) for c in good):
                excluded[(split, "the reference commits one write twice")] += len(good)
                continue
            on_groups, pools = store_cases(good, MAIN_V6, pools=True)
            combo = next((c for c in good if c["scenario"] == "combo"), None)
            if len(pools) + (combo is not None) < MAIN_V6_PER_SOURCE:
                continue
            ranked.append((combo is not None, on_groups, combo, pools))
        return [row for rank in ((True, True), (True, False), (False, True), (False, False))
                for row in ranked if (row[0], row[1]) == rank]

    def v6_draw(found, limit):
        """``({dataset: [[case] * MAIN_V6_PER_SOURCE]}, stats)``.

        The datasets share ``limit`` source tasks as equally as their pools
        allow (``_shares``). Store and family balance is greedy over the whole
        set - the store with the fewest cases so far, and within it the family
        with the fewest - so a store a dataset covers less often still catches
        up, and the M4 column does not spend itself on ``refused_retry``.
        Balance is reported, not enforced (as in ``main-v5``)."""
        targets = _shares(limit, {d: len(found[d]) for d in DATASETS})
        counts, families, out, combos = Counter(), Counter(), {}, Counter()
        for d in DATASETS:
            rows = []
            for has_combo, _, combo, pools in found[d][:targets[d]]:
                row, used = ([combo] if has_combo else []), set()
                combos[d] += int(has_combo)
                while len(row) < MAIN_V6_PER_SOURCE:
                    left = [store for store in sorted(pools) if store not in used]
                    if not left:
                        break
                    store = min(left, key=lambda s: (counts[s], s))
                    case = min(pools[store],
                               key=lambda c: (families[c["scenario"]], _rank(c["case_id"])))
                    row.append(case)
                    used.add(store)
                    counts[store] += 1
                    families[case["scenario"]] += 1
                rows.append(row)
            out[d] = rows
        stats = {d: {"sources": len(out[d]), "cases": sum(len(r) for r in out[d]),
                     "combo": combos[d], "eligible_sources": len(found[d])}
                 for d in DATASETS}
        stats["stores"] = dict(sorted(counts.items()))
        stats["m4_families"] = {f: n for f, n in sorted(families.items())
                                if f in MAIN_V6["M4"]}
        return out, stats

    v6_q, v6_smoke_q, v6_sources = [], [], {}
    for split, limit, queue in (("heldout", MAIN_V6_SOURCES, v6_q),
                                ("dev", SMOKE_V6_SOURCES, v6_smoke_q)):
        found = {d: v6_candidates(d, split) for d in DATASETS}
        rows, v6_sources[split] = v6_draw(found, limit)
        for d in DATASETS:
            # The three take turns within a source task and the source tasks
            # take turns, so a prefix is balanced over both (R7).
            queue.append([{**entry(c, d), "main": True}
                          for c in _interleave(list(zip(*rows[d])))] if rows[d] else [])

    appendix = _interleave(appendix_q) + [own["lab-gain-control"]]

    # ``main-v5`` / ``smoke-v5``: a source task is spent on one store only, so
    # every case is its own observation and n_eff equals the case count.
    def v5_draw(d, found, limit):
        """``({store: [case]}, used)``: one case per source task, stores balanced.

        Perfect balance (the same number of cases per store per dataset) and
        one case per source task cannot both hold here: ``appworld``'s dev
        split has only two eligible source tasks, so four stores could take at
        most zero each and the set came out empty. Independence is the one
        worth keeping -- it is what n_eff counts -- so every eligible source
        task gives exactly one case, and each goes to whichever store it
        exercises that has the fewest cases so far. Balance over stores is then
        as good as the pool allows, and is reported rather than enforced.
        """
        counts = {store: 0 for store in MAIN_V5}
        columns = {store: [] for store in MAIN_V5}
        families = Counter()
        for _, chosen in found[d][:limit * len(MAIN_V5)]:
            if not chosen:
                continue
            store = min(sorted(chosen), key=lambda s: (counts[s], s))
            # Within the store, the family with the fewest cases so far. A
            # store whose switches split over families needs all of them
            # fed, and taking the best-ranked case every time would spend
            # the whole M4 column on ``refused_retry``.
            case = min(chosen[store],
                       key=lambda c: (families[c["scenario"]], _rank(c["case_id"])))
            columns[store].append(case)
            counts[store] += 1
            families[case["scenario"]] += 1
        return columns, counts

    v5_q, v5_smoke_q, v5_sources = [], [], {}
    for split, limit, queue in (("heldout", MAIN_V5_SOURCES, v5_q),
                                ("dev", SMOKE_V5_SOURCES, v5_smoke_q)):
        found = {d: v2_candidates(d, split, MAIN_V5, pools=True) for d in DATASETS}
        for d in DATASETS:
            columns, counts = v5_draw(d, found, limit)
            built = {store: [{**entry(c, d), "main": True} for c in columns[store]]
                     for store in MAIN_V5}
            used = {c["source_task_id"] for column in columns.values() for c in column}
            v5_sources.setdefault(split, {})[d] = {
                "cases": sum(counts.values()), "sources": len(used), "stores": counts}
            # Stores take turns, and within a store the source tasks do, so a
            # prefix is balanced over both as far as the pool allows (R7).
            queue.append(_interleave([built[store] for store in MAIN_V5]))
    # Datasets take turns giving a source task until there are RSI_SOURCES.
    rsi_sources = _interleave(rsi_q)[:RSI_SOURCES]
    sets = {"main": _interleave(main_q), "appendix": appendix, "smoke": smoke,
            "rsi": _interleave(rsi_sources), "ablation": _interleave(ablation_q),
            "rsi-smoke": rsi_smoke, "ablation-smoke": ablation_smoke,
            "main-v2": _interleave(v2_q), "smoke-v2": _interleave(v2_smoke_q),
            "main-v3": _interleave(v3_q), "smoke-v3": _interleave(v3_smoke_q),
            "tune-v3": _interleave(v3_tune_q),
            "main-v4": _interleave(v4_q), "smoke-v4": _interleave(v4_smoke_q),
            "main-v5": _interleave(v5_q), "smoke-v5": _interleave(v5_smoke_q),
            "main-v6": _interleave(v6_q), "smoke-v6": _interleave(v6_smoke_q)}
    sets = {name: [{**c, "order": i} for i, c in enumerate(items)] for name, items in sets.items()}

    def summary(items):
        families, srcs = defaultdict(Counter), defaultdict(set)
        for c in items:
            families[c["source_dataset"]][c["scenario"]] += 1
            srcs[c["source_dataset"]].add(c["source_task_id"])
        return {d: {"cases": sum(families[d].values()), "sources": len(srcs[d]),
                    "families": dict(sorted(families[d].items()))} for d in sorted(families)}

    def by_store(items):
        counts = defaultdict(Counter)
        for c in items:
            counts[c["source_dataset"]][c["stores"][0]] += 1
        return {d: dict(sorted(counts[d].items())) for d in sorted(counts)}

    stats = {name: summary(items) for name, items in sets.items()}
    for name in ("main-v2", "smoke-v2", "ablation", "main-v3", "smoke-v3", "tune-v3",
                 "main-v4", "smoke-v4", "main-v5", "smoke-v5",
                 "main-v6", "smoke-v6"):
        stats[name]["stores"] = by_store(sets[name])
    stats["sources"] = sources
    stats["v2_sources"] = v2_sources
    stats["v5_sources"] = v5_sources
    stats["v6_sources"] = v6_sources
    stats["excluded"] = {f"{k[0]}: {k[1]}": v for k, v in sorted(excluded.items())}
    return sets, stats


VERSIONS = {"rsi": "2026-12-07", "ablation": "2026-12-08", "rsi-smoke": "2026-12-08",
            "ablation-smoke": "2026-12-08", "main-v2": "2026-12-09",
            "smoke-v2": "2026-12-09", "main-v3": "2026-12-09",
            "smoke-v3": "2026-12-09", "tune-v3": "2026-12-09",
            "main-v4": "2026-12-09", "smoke-v4": "2026-12-09",
            "main-v5": "2026-12-10", "smoke-v5": "2026-12-10",
            "main-v6": "2026-12-10", "smoke-v6": "2026-12-10"}
NOTES = {
    "main": "主表：留出集原任务（每个数据集按哈希顺序最多 20 个），只收回访、交接、登录过期、登录作废 4 族。",
    "appendix": "附录开销和过时检查集：主表原任务上的外部慢变、外部易变两族（每个数据集最多 8 个原任务，每族每个原任务 1 例），加无可复用内容的对照。",
    "smoke": "冒烟集：全部来自开发集。主表 4 族每个数据集各 2 例，另加会话接力和对照。",
    "ablation": "消融集（M1–M4）：主表原任务上的目录变化族（M1）、一个智能体读的值另一个要用的流水线／分工／跨会话族（M2）、同一会话第二三个任务族（M3，gain_tasks）、临时错误和写操作丢回复丢请求族（M4）；每个数据集每个存储最多 8 个原任务，每个原任务 1 例。",
    "rsi-smoke": "RSI 集的冒烟集：全部来自开发集、建在问题组上的原任务，流水线、分工、跨会话三族每个数据集各 1 例。",
    "ablation-smoke": "消融集的冒烟集：全部来自开发集，目录变化（M1）、跨智能体复用（M2）、同一会话的下一个任务（M3）和故障（M4）每个数据集各 2 例，来自不同原任务。",
    "main-v2": "均衡主表（main-v2）：留出集原任务，每个原任务各给 M1–M4 一例——目录变化（M1）、"
               "跨智能体复用（M2，有问题组的原任务用流水线／分工／跨会话，否则用回访／交接）、"
               "同一会话的下一个任务（M3，gain_tasks；登录过期／作废两族不在这里，那时服务器会话已死、M3 不该命中）、被拒的写被后面两个智能体再次请求"
               "（M4，refused_retry）。带问题组的原任务优先，其余按池顺序；"
               "每个数据集最多 16 个原任务。四块存储和三个数据集都均衡，消融直接在主表上做。",
    "smoke-v2": "均衡主表的冒烟集：全部来自开发集，每个数据集 2 个原任务，每个原任务 M1–M4 各一例。",
    "main-v3": "组合主表：每例一个 combo case，一段对话里同时用上 M1–M4，所以关掉一块是同一例上的配对比较。留出集原任务，每个数据集同样多个，按池顺序。结构和为什么这么建见 docs/combo-set.md。",
    "smoke-v3": "组合主表的冒烟集：开发集的 combo 例，每个数据集 2 个原任务。",
    "tune-v3": "组合主表的调参集：开发集的 combo 例，每个数据集 20 个原任务，只给 ours/autotune.py 走；主表是留出集，不参与调参。",
    "main-v5": "独立观测主表（main-v5，2026-12-10）：每个 case 来自各自的原任务，四个存储不共用原任务，"
               "所以 case 数就是有效样本量。v2–v4 的四个存储列是从同一批排名靠前的原任务里取的，"
               "一个原任务给 4 例——smoke-v2 的 24 例只站在 6 个原任务上，n_eff=6 而不是 24。"
               "同一原任务改编出的 case 共用世界状态和参考解，不是独立观测。"
               "M4 的族在这一套从 refused_retry 扩到六个（2026-12-10 补）："
               "refused_retry 只喂失败记忆那组开关（failure_index/failure_ages/failure_ttl），"
               "重试与幂等那组（unknown_write/auth/repeat_write/breaker）要 transient 和"
               "四个 lost_* 才有输入——v2–v4 的 M4 只有 refused_retry，所以 M4_hits/retries/"
               "idempotent_retries/M4_repeat_holds 在那些集合上逐例为 0，那组开关判不了。"
               "存储内部也按族均衡，否则按 case_id 排名取第一会把整列 M4 都花在 refused_retry 上。",
    "smoke-v5": "独立观测冒烟集（smoke-v5，2026-12-10）：main-v5 的开发集版本，同样一例一任务。",
    "main-v4": "五族主表（main-v4）：留出集原任务，每个原任务给 5 例——combo（一段对话里同时用上 M1–M4，"
               "关掉一块是同一例上的配对比较）加 M1–M4 各一例（族的对应同 main-v2）。"
               "只有 catalog 一族单独打 M1，所以 5 例是\"存储还均匀\"时一个原任务能给的上限，"
               "表要做大只能靠原任务：每个数据集 14 个原任务 × 3 × 5 = 210 例，四块存储各 42 例。"
               "第 1 轮步数门槛在这一套放宽到 12（其余各套仍是 10），多进 4 个 AppWorld 原任务；"
               "预算按参考解给，40 步仍在上限 52 以内。",
    "main-v6": "300 例主表（main-v6，2026-12-10）：一个原任务出 3 例——它的 combo 例（有的话，"
               "消融因此仍在同一例上配对）加上当前例数最少的两块存储。100 个原任务 × 3 = 300 例。"
               "为什么是 3：区间按原任务成组自助抽，同一原任务的 case 共用世界状态、参考解和步数预算，"
               "算一个观测。main-v4 的 5 例/任务下 300 例只站在 60 个原任务上，n_eff=60；"
               "12-10 实测过这个代价——删掉某一个 AppWorld 原任务的 5 个变体，"
               "相关工作的平均 token 从多花 4.5% 变成省 2.1%，一个题占了整张表 4~5 个百分点。"
               "反过来 main-v5 的 1 例/任务最多只能给 ~115 例，凑不到 300；"
               "2 例/任务也只有 111 个原任务合格（222 例）。所以 3 是能到 300 的最独立形状。"
               "M4 的族用 main-v5 的六个而不是只有 refused_retry，两组开关才都有输入。"
               "第 1 轮步数门槛放宽到 14（main-v4 是 12，其余各套 10）：它是唯一卡住池子的门槛，"
               "预算按参考解给，max(16, 3×14+4)=46 仍在 exp_core.lab.budget.CEILING=52 以内。"
               "数据集按各自池子能给的量尽量均分（_shares），均衡程度报出来而不是强制。",
    "smoke-v6": "300 例主表的冒烟集（smoke-v6，2026-12-10）：开发集，同样一个原任务 3 例，6 个原任务 18 例。",
    "smoke-v4": "五族主表的冒烟集：全部来自开发集，每个数据集 2 个原任务，每个原任务 combo 加 M1–M4 各一例。",
    "rsi": "RSI 集：lab-team 的三种多智能体场景（流水线接力、分工汇总、跨会话接力）建在基准任务上，每族 20 例。后面的智能体间接问一组值（先查列表再逐个读），中途有一次写。原任务取主表的原任务，按池顺序、数据集轮流，三族都合格且都建在问题组上才收，三族共用这 20 个原任务。",
}


def main(argv=None):
    sets, stats = select()
    for name, items in sets.items():
        OUTPUTS[name].write_text(json.dumps({
            "version": f"{name}-{VERSIONS.get(name, '2026-12-04')}", "suite": "lab", "seed": SEED,
            "rules": "data/select_sets.py; docs/main-set-draft.md R1-R8",
            "note": NOTES[name], "cases": items}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        print(f"{name}: {len(items)} cases -> {OUTPUTS[name].relative_to(DATA.parent)}")
    print(json.dumps({k: stats[k] for k in (*OUTPUTS, "v2_sources", "v5_sources", "v6_sources", "excluded")},
                     ensure_ascii=False, indent=1))
    return 0
