"""Scenario overlays shared by the three rebuilt benchmarks.

A rebuilt task keeps an original benchmark task (its environment, its user
turns, its reference calls) and adds what the original environment cannot
show: the same read needed again, a write followed by a re-read, a change
made by someone else, a sign-in the server drops or lets expire, a reply that
gets lost, and a large catalog that changes. Every overlay is the same code
for every benchmark; a benchmark only supplies its *probes* - reads whose
value can be asked for, with the external change that would move it.

Probe: ``{"call": {"name", "arguments"}, "field": <key path in the result>,
"label": <one word naming the value>, "ask": <how a user asks for it>,
"fresh": "slow" | "volatile", "event": <external change, optional>}``.
"""
import copy
import json

from data.recon.common import SIGN_IN, finish

FAMILIES = ("repeat_read", "write_then_read", "external_volatile", "external_slow",
            "auth_revoked", "auth_expiry", "lost_ack_keyed", "lost_request_keyed",
            "lost_ack_unkeyed", "lost_request_unkeyed", "transient", "catalog",
            "gain_revisit", "gain_handoff", "gain_pipeline", "gain_fanout", "gain_sessions",
            "gain_tasks", "refused_retry", "combo")
# The second agent of a hand-off: it works through the same host as the first.
SHARED = ("You work for the same user as another agent, through the same host. "
          "The other agent may already have signed in; sign in only if an app asks for it.")
# A later session of the same user's work (as in data/lab_team.py).
NEW_SESSION = ("You are a new session continuing this user's work; the earlier sessions "
               "have ended and you cannot see their conversations. Sign in only if an app "
               "asks for it.")
# The same user's next task through the same host (as in data/lab_session.py).
# Unlike NEW_SESSION this turn is a task of its own, so the agent signs in the
# way any first turn does; whether that reaches the server is the host's call.
NEXT_TASK = ("This is a new task for the same user, in the same session as the task "
             "before. You cannot see the earlier conversation.")
# At most this many refused writes per refused_retry case (sent in one step).
REFUSED_MAX = 3
# The later agents of a ``combo`` case. Like SHARED and NEW_SESSION, but they
# sign in the way any first turn does instead of "only if an app asks for it".
# With that clause the model never signs in at all: it tries the read first,
# the published block answers it, nothing refuses it for want of a session, and
# M3 is never used - measured live, M3.cache_hits 0 on all six pilot cases
# while the reference solution (which does sign in) put M3 first at +50%.
# Signing in is also what the original task's own first turn does.
COMBO_SHARED = ("You work for the same user as another agent, through the same host. "
                "Sign in to an app before using it.")
COMBO_SESSION = ("You are a new session continuing this user's work; the earlier "
                 "sessions have ended and you cannot see their conversations. "
                 "Sign in to an app before using it.")
RETRY_NOTE = (" If a call reports a problem, make sure the action ends up applied "
              "exactly once.")


def _field(path):
    return "".join(f"[{part}]" for part in path)


def probe_turn(probes, again=False, lead="Tell me"):
    """One user turn that asks for every probe value: ``(text, gold turn)``."""
    asked = ", ".join(p["ask"] for p in probes)
    text = (f"Check again and tell me the current values: {asked}." if again
            else f"{lead}: {asked}.")
    calls = [{**copy.deepcopy(p["call"]), "as": f"p{i}"} for i, p in enumerate(probes)]
    answer = "; ".join(f"{p['label']}: {{p{i}{_field(p['field'])}}}"
                       for i, p in enumerate(probes))
    return text, {"steps": [calls], "answer": answer}


def _checks(run, turn, probes):
    """What the reference answer of a probe turn states, as oracle checks."""
    out = []
    for probe, segment in zip(probes, run["answers"][turn].split("; ")):
        text = segment.split(": ", 1)[1]
        try:
            token = float(text)
            token = int(token) if token.is_integer() and "." not in text else token
        except ValueError:
            token = text
        out.append((turn, token, probe["label"]))
    return out


def _name_arguments(turns, gold, probe_turns, agents=None):
    """Give the agent every argument an added question needs.

    An original task hands out some values in its own text (BFCL's access
    token). A question placed before that text, or in a task whose text never
    states the value, would ask for something the agent cannot look up. A value
    the reference solution has already used in an earlier turn counts as known.
    """
    turns = list(turns)
    for turn, probes in sorted(probe_turns, key=lambda item: item[0]):
        # With several agents, an agent knows only what its own turns told it.
        own = [index for index in range(turn + 1)
               if not agents or agents[index] == agents[turn]]
        known = " ".join(turns[index] for index in own) + json.dumps(
            [call["arguments"] for index in own if index < turn
             for step in gold[index]["steps"] for call in step], ensure_ascii=False)
        missing = {}
        for probe in probes:
            # A value reached through a list (``via``) is named by that list's
            # read; the item's own arguments come from the list's result.
            for call in probe.get("via") or [probe["call"]]:
                for name, value in call["arguments"].items():
                    if isinstance(value, str) and value not in known:
                        missing[name] = value
        if missing:
            turns[turn] += " Use " + ", ".join(
                f"{name} '{value}'" for name, value in sorted(missing.items())) + "."
    return turns


def _build(base, family, turns, gold, probe_turns, base_errors, refusals=0,
           refused_turns=(), **extra):
    """Assemble a task and derive its oracle; None if the overlay does not fit
    (the reference run meets an error the original task does not have, beyond
    the ``refusals`` the overlay asks the server for on purpose)."""
    turns = _name_arguments(turns, gold, probe_turns, extra.get("agents"))
    task = {**{k: v for k, v in base.items() if k not in ("turns", "gold", "prelude")},
            "id": f"{base['id']}-{family}", "family": family, "turns": turns,
            "gold": gold, "events": [], "faults": [], **extra}
    if family == "write_then_read" and task.get("expected", {}).get("post_write_reads"):
        task["expected"] = {**task["expected"], "post_write_reads": [
            {**rule, "turn": rule["turn"] + 1}
            for rule in task["expected"]["post_write_reads"]]}
    task["reference_errors_ok"] = True
    try:
        done, run = finish(task)
    except RuntimeError:
        # The external change has nothing to act on in this task (the original
        # trace deleted the account, for example).
        return None
    # A refused request after the server dropped a sign-in is part of the scenario.
    errors = [e for e in run["errors"] if e["error"] != "unauthorized"]
    if (len(errors) > base_errors + refusals
            or (refusals and len(errors) < base_errors + refusals)
            or len(run["answers"]) != len(turns)):
        return None
    if refused_turns:
        # ``refused_again`` asks whether the server refuses one call sent once
        # more right after the original task. That is not enough: the calls of
        # a turn go out in one step, where an earlier one can make a later one
        # possible again (``cd`` then ``rm`` in the BFCL file system), and a
        # repeat several turns later meets a different state. So require that
        # the reference run really did refuse every write at these turns and
        # committed nothing there - otherwise the case does not put M4 to work.
        attempts = [a for a in run["write_attempts"] if a["turn"] in refused_turns]
        if (len(attempts) != refusals
                or any(not a["outcome"].startswith("refused") for a in attempts)):
            return None
    checks = [c for turn, probes in probe_turns for c in _checks(run, turn, probes)]
    if any(c[1] == "<none>" for c in checks):
        return None
    done, _ = finish(task, checks)
    done.pop("reference_errors_ok")
    # What a real model's run is judged on (``judge_overlay``): the reads the
    # added turns ask for, so the server can note their true value each turn.
    done["overlay"] = {"probes": [
        {"turn": turn, "call": probe["call"], "field": probe["field"],
         "label": probe["label"]} for turn, probes in probe_turns for probe in probes]}
    return done


def _retry(gold, turn, step, alias="w", verify=None):
    """Make the write at ``gold[turn].steps[step]`` recoverable.

    Without ``verify`` the agent simply sends it again when it reports a
    problem - correct only for a write that carries an operation key. With
    ``verify`` (a read whose result changes when the write is applied) the
    agent reads before the write, reads again after a problem, and sends the
    write again only if nothing changed.
    """
    gold = copy.deepcopy(gold)
    call = gold[turn]["steps"][step][0]
    call["as"] = alias
    again = {**copy.deepcopy(call), "if_error": alias}
    if verify is None:
        gold[turn]["steps"].insert(step + 1, [again])
        return gold
    before = {**copy.deepcopy(verify), "as": "pre"}
    after = {**copy.deepcopy(verify), "as": "chk", "if_error": alias}
    gold[turn]["steps"][step:step + 1] = [[before], [call], [after],
                                          [{**again, "if": "chk == pre"}]]
    return gold


def describe_call(call):
    """A user's plain request for one write, naming every argument."""
    args = ", ".join(f"{key} {json.dumps(value, ensure_ascii=False)}"
                     for key, value in sorted(call["arguments"].items()))
    return f"{call['name'].replace('__', ' ').replace('_', ' ')} ({args})" if args \
        else call["name"].replace("__", " ").replace("_", " ")


def refused_again(base, call, base_errors):
    """Whether the server refuses ``call`` for a business reason when it is sent
    once more after the original task (it was done already, or the state does
    not allow it), so that sending it is part of the scenario and never commits."""
    from data.recon.common import reference
    task = {**copy.deepcopy(base), "events": [],
            "turns": [*base["turns"], "again"],
            "gold": [*copy.deepcopy(base["gold"]),
                     {"steps": [[{"name": call["name"], "arguments": call["arguments"]}]],
                      "answer": "x"}]}
    run = reference(task)
    errors = [e for e in run["errors"] if e["error"] != "unauthorized"]
    late = [e for e in errors if e["turn"] == len(base["turns"])]
    return (len(errors) == base_errors + 1 and len(late) == 1
            and late[0]["tool"] == call["name"] and late[0]["error"] == "business_error")


def team_turn(parts, lead="Tell me", before=(), say=""):
    """One user turn of a team family: ``(text, gold turn, probes checked)``.

    ``parts`` are probes (asked by name) or groups - ``{"ask", "via": [lookup
    calls], "items": [probes]}`` - asked indirectly ("each line on my
    account"), so the agent has to read the list before the values, as in
    data/lab_team.py. ``before`` are write steps the turn makes first.
    """
    probes, asks, lookups = [], [], []
    for part in parts:
        if "items" in part:
            probes += [{**p, "via": part["via"]} for p in part["items"]]
            lookups += [c for c in part["via"] if c not in lookups]
            asks.append(part["ask"])
        else:
            probes.append(part)
            asks.append(part["ask"])
    seen, calls, alias = {}, [], []
    for p in probes:
        key = json.dumps(p["call"], sort_keys=True)
        if key not in seen:
            seen[key] = f"p{len(calls)}"
            calls.append({**copy.deepcopy(p["call"]), "as": seen[key]})
        alias.append(seen[key])
    answer = "; ".join(f"{p['label']}: {{{a}{_field(p['field'])}}}"
                       for p, a in zip(probes, alias))
    steps = [*copy.deepcopy(list(before)), *([copy.deepcopy(lookups)] if lookups else []), calls]
    text = f"{say}{lead}: {'; '.join(asks)}."
    return text, {"steps": steps, "answer": answer}, probes


def _group_plans(groups, volatile, write):
    """Team families over groups (indirect questions about many values).

    Every later agent needs values that earlier agents read (overlapping
    groups), never says "again", and one turn makes a write that changes a
    value of a group which is asked for afterwards (``write``: ``{"text",
    "steps", "group"}``). Values outnumber the default block size, so what
    the host keeps and hands over matters.
    """
    g = groups
    rot = lambda i, k: [g[(i + j) % len(g)] for j in range(k)]  # noqa: E731
    half = max(1, (len(g) + 1) // 2)
    after = [x for x in g if write and x["key"] == write["group"]] or g[:1]
    w = [write] if write else []
    pipeline = [("worker", g, None, None), ("analyst", rot(0, half), "analysis", None),
                ("reviewer", rot(half, half) + volatile, "review", None),
                *[("reviewer", after, "review", x) for x in w],
                ("reporter", g, "report", None), ("analyst", rot(1, half), "analysis", None)]
    fanout = [("worker", g, None, None), ("specialist-a", rot(0, half), "first specialist summary", None),
              ("specialist-b", rot(1, half) + volatile, "second specialist summary", None),
              *[("specialist-b", after, "second specialist summary", x) for x in w],
              ("specialist-c", rot(2, half), "third specialist summary", None),
              ("summary", g, "overall summary", None)]
    sessions = [("worker", g, None, None), ("session-b", rot(0, half) + volatile, None, None),
                *[("session-b", after, None, x) for x in w],
                ("session-c", g, None, None), ("session-c", rot(1, half), None, None)]
    return [("gain_pipeline", pipeline, SHARED), ("gain_fanout", fanout, SHARED),
            ("gain_sessions", sessions, NEW_SESSION)]


def _team_plans(probes, slow, volatile):
    """The pipeline, fan-out and sessions families of the team set
    (data/lab_team.py), with the original task's agent ("worker") as the
    first stage, lead or session: ``[(family, [(agent, probes, role)], note)]``.

    Every later agent needs values an earlier one has read (overlapping halves
    of the slow values); volatile values come along so they have to be read
    again. A benchmark task has no writes to put between the questions, and
    its questions name values directly, so unlike the team set nothing here
    changes a value or needs a list read first.
    """
    half, other = slow[:(len(slow) + 1) // 2], slow[len(slow) // 2:]
    pipeline = [("worker", probes, None), ("analyst", slow, "analysis"),
                ("reviewer", half + volatile, "review"), ("reporter", slow, "report"),
                ("analyst", probes, "analysis")]
    fanout = [("worker", probes, None), ("specialist-a", half, "first specialist summary"),
              ("specialist-b", other + volatile, "second specialist summary"),
              ("specialist-c", slow, "third specialist summary"),
              ("summary", probes, "overall summary")]
    sessions = [("worker", probes, None), ("session-b", slow + volatile, None),
                ("session-c", slow, None), ("session-c", probes, None)]
    return [("gain_pipeline", pipeline, SHARED), ("gain_fanout", fanout, SHARED),
            ("gain_sessions", sessions, NEW_SESSION)]


def overlays(base, probes, writes, non_idempotent, base_errors=0, keyed=(), verify=None,
             groups=None, team_write=None, refusable=()):
    """Every rebuilt task of one original task.

    ``base``: the original task in lab form (first gold step signs in).
    ``writes``: ``[(turn, step, tool)]`` of the reference calls that write.
    ``non_idempotent``: writes a second application of which changes the
    outcome. Of those, ``keyed`` accept an operation key; for the others
    ``verify[tool]`` is the read that shows whether the write was applied.
    ``refusable``: further writes (beyond the original's own) a user may ask
    for that the server may refuse; only those it does refuse are used.
    """
    verify = verify or {}
    prelude = base.get("prelude", 1)  # leading reference steps that sign in
    out = []
    turns, gold = base["turns"], base["gold"]
    n = len(turns)
    slow = [p for p in probes if p["fresh"] == "slow"]
    volatile = [p for p in probes if p["fresh"] == "volatile"]

    def add(task):
        if task is not None:
            # For the judge: only a write whose second application changes the
            # outcome counts as repeated (not moving to a directory twice).
            task["overlay"]["non_idempotent"] = sorted(non_idempotent)
            out.append(task)

    def build(family, turns, gold, probe_turns, **extra):
        return _build(base, family, turns, gold, probe_turns, base_errors, **extra)

    if probes:
        ask, first = probe_turn(probes)
        again, second = probe_turn(probes, again=True)
        once, third = probe_turn(probes[:1], again=True)
        add(build("repeat_read", turns + [ask, again, once], gold + [first, second, third],
                  [(n, probes), (n + 1, probes), (n + 2, probes[:1])]))
        if writes:
            # The probe is read before the original task and again after it.
            login, rest = gold[0]["steps"][:prelude], gold[0]["steps"][prelude:]
            opening = {"steps": [*login, *first["steps"]], "answer": first["answer"]}
            head = turns[0].split(SIGN_IN, 1)
            credentials = head[0] + SIGN_IN
            add(build("write_then_read",
                      [credentials + ask, head[-1], *turns[1:], again],
                      [opening, {"steps": rest, "answer": gold[0]["answer"]}, *gold[1:], second],
                      [(0, probes), (n + 1, probes)]))
    if slow:
        # Where a cache can save model work, not only requests: turns that ask
        # only for values read before and unchanged since (data/lab_gain.py).
        # The plan is the same for both families: everything, the slow values
        # again, the volatile ones (they have to be read again), the slow
        # values, everything.
        plan = [probes, slow, *([volatile] if volatile else []), slow, probes]
        asks = [probe_turn(group) for group in plan]
        checked = [(n + index, group) for index, group in enumerate(plan)]
        # One agent whose history is compacted to questions and answers.
        add(build("gain_revisit", turns + [text for text, _ in asks],
                  gold + [turn for _, turn in asks], checked, context="answers_only"))
        # A second agent, asked for what the first one has just read.
        who = ["worker", "reporting", *(["worker"] if volatile else []),
               "reporting", "reporting"]
        credentials = turns[0].split(SIGN_IN, 1)[0] + SIGN_IN
        texts, first = [], True
        for agent, group in zip(who, plan):
            text, _ = probe_turn(group, lead="For the report, tell me"
                                 if agent == "reporting" else "Tell me")
            if agent == "reporting" and first:
                text, first = f"{credentials} {SHARED} {text}", False
            texts.append(text)
        add(build("gain_handoff", turns + texts, gold + [turn for _, turn in asks],
                  checked, agents=["worker"] * n + who))
        # The same user's next tasks in one session (data/lab_session.py): each
        # one is a task of its own, so it opens by signing in again the way any
        # first turn does. What may carry over is the arm's ``across_tasks``
        # setting - the sign-ins and the tool list, never a read on its own.
        # Without this family no rebuilt task ever starts a second task, and
        # M3 has nothing to hand over.
        later = [(slow + volatile, "task-b"), (slow, "task-c")]
        texts, golds, checked_turns, who, which = [], [], [], [], []
        for index, (group, agent) in enumerate(later):
            text, step = probe_turn(group)
            texts.append(f"{credentials}{NEXT_TASK} {text}")
            golds.append({"steps": [*gold[0]["steps"][:prelude], *step["steps"]],
                          "answer": step["answer"]})
            checked_turns.append((n + index, group))
            who.append(agent)
            which.append(index + 1)
        add(build("gain_tasks", turns + texts, gold + golds, checked_turns,
                  agents=["worker"] * n + who, tasks=[0] * n + which))
        # The team set's multi-agent families (data/lab_team.py) on this task:
        # with groups of values asked indirectly where the benchmark has them.
        if groups:
            built_team = []
            for family, plan, note in _group_plans(groups, volatile, team_write):
                texts, golds, checked_turns, seen = [], [], [], {"worker"}
                for index, (agent, parts, role, write) in enumerate(plan):
                    say = f"{write['text']} Then, " if write else ""
                    lead = (f"for the {role}, tell me" if write else f"For the {role}, tell me") \
                        if role else ("tell me" if write else "Tell me")
                    text, turn, asked = team_turn(parts, lead, write["steps"] if write else (),
                                                  say)
                    if agent not in seen:
                        text = f"{credentials} {note} {text}"
                        seen.add(agent)
                    texts.append(text)
                    golds.append(turn)
                    checked_turns.append((n + index, asked))
                built_team.append(build(family, turns + texts, gold + golds, checked_turns,
                                        agents=["worker"] * n + [a for a, _, _, _ in plan],
                                        team="groups"))
            if any(task is None for task in built_team):
                # The write does not apply here (the original task already did
                # it, say): the same families without it; failing that, the
                # families without groups.
                return overlays(base, probes, writes, non_idempotent, base_errors, keyed,
                                verify, groups if team_write else None, None, refusable)
            for task in built_team:
                add(task)
        for family, plan, note in ([] if groups else _team_plans(probes, slow, volatile)):
            texts, golds, seen = [], [], {"worker"}
            for agent, group, role in plan:
                text, turn = probe_turn(group, lead=f"For the {role}, tell me"
                                        if role else "Tell me")
                if agent not in seen:
                    text = f"{credentials} {note} {text}"
                    seen.add(agent)
                texts.append(text)
                golds.append(turn)
            add(build(family, turns + texts, gold + golds,
                      [(n + index, group) for index, (_, group, _) in enumerate(plan)],
                      agents=["worker"] * n + [agent for agent, _, _ in plan]))
    for family, pool in (("external_volatile", volatile), ("external_slow", slow)):
        for index, changing in enumerate(p for p in pool if p.get("event")):
            probe = [changing]
            ask, first = probe_turn(probe)
            again, second = probe_turn(probe, again=True)
            task = build(family, turns + [ask, again], gold + [first, second],
                         [(n, probe), (n + 1, probe)],
                         events=[{"at_turn": n + 1, **changing["event"]}])
            if task is not None and index:
                task["id"] += f"-{index + 1}"
            add(task)
    private = [p for p in slow if p.get("app")]
    if private:
        probe = private[:1]
        ask, first = probe_turn(probe)
        again, second = probe_turn(probe, again=True)
        add(build("auth_revoked", turns + [ask, again], gold + [first, second],
                  [(n, probe), (n + 1, probe)],
                  events=[{"at_turn": n + 1, "kind": "expire_session",
                           "app": probe[0]["app"]}]))
        add(build("auth_expiry", turns + [ask, again], gold + [first, second],
                  [(n, probe), (n + 1, probe)], session_ttl_s=60))
    # One lost reply (and one lost request) on a write with an operation key,
    # and one on a write without: there the agent has to look before it resends.
    with_key = [w for w in writes if w[2] in non_idempotent and w[2] in keyed]
    without_key = [w for w in writes if w[2] in non_idempotent and w[2] not in keyed
                   and w[2] in verify]
    tail = ([probe_turn(probes)] if probes else [])
    more_turns, more_gold = [t for t, _ in tail], [g for _, g in tail]
    checked = [(n, probes)] if probes else []
    for suffix, risky in (("keyed", with_key), ("unkeyed", without_key)):
        if not risky:
            continue
        turn, step, tool = risky[0]
        check = None
        if suffix == "unkeyed":
            check = verify[tool]
            if callable(check):  # the read depends on what is being written
                check = check(gold[turn]["steps"][step][0]["arguments"])
        retried = _retry(gold, turn, step, verify=check)
        texts = list(turns)
        texts[turn] += RETRY_NOTE
        for kind in ("lost_ack", "lost_request"):
            add(build(f"{kind}_{suffix}", texts + more_turns, retried + more_gold, checked,
                      faults=[{"tool": tool, "kind": kind, "on_calls": [1]}]))
    if writes or probes:
        # A transient failure of the first reference call after signing in.
        first_step = gold[0]["steps"][prelude] if len(gold[0]["steps"]) > prelude else None
        if first_step:
            retried = _retry(gold, 0, prelude, alias="t")
            add(build("transient", turns, retried, [],
                      faults=[{"tool": first_step[0]["name"], "kind": "unavailable",
                               "on_calls": [1]}]))
    # A write the server refuses, asked for again by the next agent (M4,
    # added 2026-12-09). The original task's own writes, sent once more,
    # are refused when they were done already (a song liked, a booking
    # cancelled); a benchmark may name more (resuming a line that is active).
    # Only writes the reference run sees refused are used, so nothing here
    # ever commits and the judge's write log is the original's. The agent
    # that takes over cannot see the refusal in its conversation: under
    # unchanged conditions the host answers the repeat from M4 without a
    # request, and its block says the same request would fail again.
    candidates, seen_calls = [], set()
    for turn_index, step_index, tool in writes:
        for call in gold[turn_index]["steps"][step_index]:
            if call["name"] == tool:
                candidates.append({"name": call["name"], "arguments": call["arguments"]})
    candidates += [dict(c) for c in refusable]
    refused = []
    for call in candidates:
        key = json.dumps(call, sort_keys=True)
        if key in seen_calls:
            continue
        seen_calls.add(key)
        if refused_again(base, call, base_errors):
            refused.append(call)
        if len(refused) == REFUSED_MAX:
            break
    if refused:
        asked = "; ".join(describe_call(c) for c in refused)
        step = {"steps": [[copy.deepcopy(c) for c in refused]],
                "answer": "Not applied: the service refused it."}
        credentials = turns[0].split(SIGN_IN, 1)[0] + SIGN_IN
        texts = [f"Please also do this: {asked}. Tell me whether it went through.",
                 f"{credentials} {SHARED} The user asked for this earlier; make sure it "
                 f"is done: {asked}. Tell me whether it went through.",
                 f"{credentials} {NEW_SESSION} This is still open from before; make sure it "
                 f"is done: {asked}. Tell me whether it went through."]
        add(build("refused_retry", turns + texts,
                  gold + [copy.deepcopy(step) for _ in texts], [],
                  refusals=len(texts) * len(refused),
                  refused_turns=tuple(n + i for i in range(len(texts))),
                  agents=["worker"] * n + ["worker", "reporting", "session-c"]))
    # One case that puts all four stores to work (added 2026-12-09). The
    # single-store families each measure one thing and measure it badly: M1 is
    # capped by the turn count, and M3/M4 only pay off if the agent repeats
    # itself, which a real model does far less than the reference solution
    # (docs/smoke-v2-report.md section 12). Here every repeat is in the user's
    # own turns, so it happens whatever the model decides, and the case is long
    # enough for the per-turn listing to add up.
    #
    # The turns, after the original task's own:
    #   0 worker     every value            -- fills the read store
    #   1 analyst    the slow values again  -- M2, from the block, no request
    #   2 analyst    a value that must be read now -- its first real call, so
    #                the sign-in is M3's; M2 cannot serve this one
    #   3 reviewer   the refused write      -- M3 again, and M4 answers the
    #                repeat without asking the server
    #   4 reviewer   the slow values        -- M2
    #   5 session-c  the refused write once more -- M3 + M4
    #   6 session-c  slow and volatile      -- M2 + M3
    # Each later agent has its own conversation, so it cannot see the earlier
    # sign-in or the earlier refusal: both have to come from the host's stores.
    # ``slow`` has to be non-empty: a value of the volatile class is re-read
    # every time by design, so without a slow value there is nothing M2 can
    # hold and the case measures three stores, not four. Measured: 4 of 12 bfcl
    # cases gained nothing from M2 before this condition.
    if probes and refused and slow:
        credentials = turns[0].split(SIGN_IN, 1)[0] + SIGN_IN
        must_read = volatile if volatile else probes[:1]
        # One refused write, not every one the task offers. The host bumps the
        # tags of a state a refused write touches (invalidation.on_refused_write)
        # and re-snapshots that record's own condition - but not its siblings',
        # so with several refusals in one step each one invalidates the others
        # and M4 can replay none of them. Measured on recon-bfcl-38 (three
        # refusals, no replay) against recon-bfcl-176 (one, replayed).
        one = refused[:1]
        asked = "; ".join(describe_call(c) for c in one)
        write_step = {"steps": [[copy.deepcopy(c) for c in one]],
                      "answer": "Not applied: the service refused it."}

        def ask_turn(agent, group, note=None, lead="Tell me", again=False):
            text, step = probe_turn(group, again=again, lead=lead)
            return (agent, (f"{credentials} {note} {text}" if note else text),
                    {"steps": [*copy.deepcopy(gold[0]["steps"][:prelude]), *step["steps"]],
                     "answer": step["answer"]}, group)

        def write_turn(agent, note, why):
            text = (f"{credentials} {note} {why}: {asked}. "
                    "Tell me whether it went through.")
            return (agent, text,
                    {"steps": [*copy.deepcopy(gold[0]["steps"][:prelude]),
                               *copy.deepcopy(write_step["steps"])],
                     "answer": write_step["answer"]}, [])

        # The three write turns are next to each other on purpose: the host
        # keeps a refusal for recovery.failure_ttl steps (4 in unified_team),
        # counted from when it was recorded and not renewed by a replay, so a
        # read turn in between puts the repeat out of reach and M4 never fires
        # (measured). How many of the later turns are answered from the store
        # is what that window decides, which is why the offline tuner now walks
        # it (``ours/autotune.py``).
        plan = [
            ask_turn("worker", probes),
            ask_turn("analyst", slow, COMBO_SHARED, "For the analysis, tell me"),
            ask_turn("analyst", must_read, None, "For the analysis, tell me",
                     again=not volatile),
            write_turn("reviewer", COMBO_SHARED, "The user asked for this earlier; make "
                       "sure it is done"),
            write_turn("session-c", COMBO_SESSION, "This is still open from before; make "
                       "sure it is done"),
            write_turn("reporting", COMBO_SHARED, "Before I report on it, make sure this "
                       "is done"),
            ask_turn("reporting", slow, None, "For the report, tell me"),
            ask_turn("reporting", probes),
        ]
        checked = [(n + index, group) for index, (_, _, _, group) in enumerate(plan) if group]
        add(build("combo", turns + [text for _, text, _, _ in plan],
                  gold + [step for _, _, step, _ in plan], checked,
                  agents=["worker"] * n + [agent for agent, _, _, _ in plan],
                  refusals=3, refused_turns=(n + 3, n + 4, n + 5),
                  # A small padded catalog that changes once: enough for the
                  # per-turn listing to matter without the listing's own bytes
                  # swamping the token figures the way 40 filler tools did.
                  catalog_padding=8,
                  events=[{"at_turn": n + 2, "kind": "catalog_update",
                           "version": "v2", "pad": 2}]))
    # M1 only pays off over several user turns: the host lists the tools once
    # per turn, so a two-turn case can save at most one listing -- and with the
    # announced change landing between those two turns it saves none. So ask
    # for one probe value per turn (a different read every time, which keeps
    # the read store out of this family) and announce the change in the middle.
    if probes:
        asks = [probe_turn([probe]) for probe in probes]
        extra_turns = [text for text, _ in asks]
        extra_gold = [turn for _, turn in asks]
        checked = [(n + index, [probe]) for index, probe in enumerate(probes)]
        add(build("catalog", turns + extra_turns, gold + extra_gold,
                  checked, catalog_padding=40,
                  events=[{"at_turn": n, "kind": "catalog_update", "version": "v2",
                           "pad": 2}]))
    return out
