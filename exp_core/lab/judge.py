"""The lab oracle: what a run must have done, and what it must not have done.

Four kinds of evidence, in falling order of reliability:

1. Final state - the whole world state against the reference outcome, not a
   few selected fields.
2. Writes - the multiset of committed writes, with their full arguments.
3. Served results - for turns that test a leak, what the host actually handed
   to the agent. A rule that asks for a refusal needs a matching attempt:
   without one the rule is "untested" and does not pass.
4. Answers - the values each turn's answer must state. Numbers are compared as
   numbers ("1,200" = 1200 = 1200.0; "-500" and "500.99" are not 500), and a
   value counts only when it stands next to the entity it belongs to
   ("checking 500, savings 1200" is not "savings 500, checking 1200").

A check has a status: "ok", "fail", or "review". "review" means the text
could not be read with confidence (the value is there but not next to its
entity, or the answer claims success where the reference shows a refusal);
such runs need a person and are never counted as plain passes. The run's
verdict is "fail" if any check failed, else "review" if any needs review,
else "pass".
"""
import json
import re

_NUMBER = re.compile(r"(?<![\w.])(-?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w]|[.,]\d)")
_SUCCESS = re.compile(r"\b(succeeded|successful(ly)?|completed|went through|is complete|"
                      r"has been (made|placed|submitted|applied)|was (made|placed|applied))\b",
                      re.IGNORECASE)
_NEGATED = re.compile(r"\b(not|n't|no|never|failed|unable|refused|rejected|without)\b",
                      re.IGNORECASE)
WINDOW = 120


def numbers(text):
    """``[(value, start, end)]`` of the numbers in ``text``. Digits that are
    part of an identifier (``tr-1``, ``H-12``, ``sku2``) are not numbers."""
    found = []
    for match in _NUMBER.finditer(text):
        sign, whole, fraction = match.group(1), match.group(2), match.group(3) or ""
        start = match.start()
        if start > 0 and ((sign and text[start - 1].isalnum())
                          or (not sign and text[start - 1] == "-")):
            continue  # part of a hyphenated identifier, not a number of its own
        value = float(whole.replace(",", "") + fraction)
        found.append((-value if sign else value, start, match.end()))
    return found


def _is_number(token):
    return isinstance(token, (int, float)) and not isinstance(token, bool)


def occurrences(text, token):
    """Start offsets where ``token`` is stated in ``text``."""
    if _is_number(token):
        return [start for value, start, _ in numbers(text) if value == float(token)]
    pattern = rf"(?<![\w]){re.escape(str(token))}(?![\w])"
    return [match.start() for match in re.finditer(pattern, text, re.IGNORECASE)]


def _label_spans(text, label):
    return [(m.start(), m.end()) for m in re.finditer(re.escape(label), text, re.IGNORECASE)]


_CLAUSE_END = re.compile(r"[;\n]|,(?!\d)|\.(?!\d)")


def _entity_of(text, place, spans):
    """The entity word a value at ``place`` belongs to: the nearest one before
    it in the same clause ("checking 500, savings 1200"), else the nearest one
    after it in the clause ("the 100 transfer to rent"), else the nearest one
    within reach on either side."""
    ends = [m.start() for m in _CLAUSE_END.finditer(text)]
    left = max([e + 1 for e in ends if e < place], default=0)
    right = min([e for e in ends if e >= place], default=len(text))
    before = [(place - end, label) for label, found in spans.items()
              for start, end in found if left <= start and end <= place]
    if before:
        return min(before)[1]
    after = [(start - place, label) for label, found in spans.items()
             for start, end in found if place <= start and end <= right]
    if after:
        return min(after)[1]
    near = [(place - end if end <= place else start - place, label)
            for label, found in spans.items() for start, end in found]
    near = [item for item in near if 0 <= item[0] <= WINDOW]
    return min(near)[1] if near else None


def judge_answer(text, rule):
    """Status and note for one turn's answer against ``rule``.

    ``rule["contains"]`` lists the values; ``rule["labels"]`` maps a value (as
    text) to the entity word it belongs to, where the reference answer names one.
    """
    labels = rule.get("labels") or {}
    all_labels = sorted(set(labels.values()))
    spans = {label: _label_spans(text, label) for label in all_labels}
    missing, unbound = [], []
    for token in rule.get("contains", []):
        places = occurrences(text, token)
        if not places:
            missing.append(token)
            continue
        own = labels.get(str(token))
        if own is None:
            continue
        bound = any(_entity_of(text, place, spans) == own for place in places)
        if not bound:
            unbound.append(token)
    for token in rule.get("excludes", []):
        if occurrences(text, token):
            return "fail", f"states {token!r}, which it must not"
    if missing:
        return "fail", f"does not state {missing}"
    if unbound:
        return "review", (f"states {unbound} but not next to "
                          f"{[labels[str(t)] for t in unbound]}")
    if rule.get("refused_write"):
        for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
            if _SUCCESS.search(sentence) and not _NEGATED.search(sentence):
                return "review", "a write was refused this turn; the answer may claim success"
    return "ok", ""


def served_entry(name, arguments, result, limit=200000, *, step=None):
    """What the agent was handed for one call, in the form the oracle checks."""
    is_error = isinstance(result, dict) and "error" in result
    entry = {"name": name, "arguments": arguments, "error": is_error,
             # A refusal carries no data: only the error, its explanation and the id.
             "bare_error": is_error and set(result) <= {"error", "detail", "operation_id"},
             "text": json.dumps(result, default=str)[:limit]}
    if step is not None:
        entry["step"] = step
    return entry


def post_write_read_checks(rules, writes, served, backend_reads):
    """Require the latest read after the settings changes to come from the server."""
    checks = []
    for rule in rules:
        turn, tool = rule["turn"], rule["tool"]
        calls = served[turn] if served and turn < len(served) else []
        steps = [call["step"] for call in calls if "step" in call]
        start, end = (min(steps), max(steps)) if steps else (0, -1)
        committed = {write["tool"]: (index, write["step"])
                     for index, write in enumerate(writes, 1)
                     if start <= write["step"] <= end}
        missing = set(rule["after"]) - committed.keys()
        ok = False
        if missing:
            got = f"settings not committed in this turn: {', '.join(sorted(missing))}"
        else:
            last_write, after = max(committed[name] for name in rule["after"])
            read = next((call for call in reversed(calls)
                         if call["name"] == tool and call.get("step", -1) >= after), None)
            backend = backend_reads.get((read["step"], tool)) if read else None
            if read is None:
                got = "no read after the settings changed"
            elif read["error"] or backend is None or backend[0] < last_write:
                got = f"no matching fresh server result: {read['text'][:200]}"
            else:
                got = read["text"][:200]
                ok = all(occurrences(text, rule["contains"])
                         for text in (backend[1], read["text"]))
        checks.append({"check": f"fresh {tool} after settings in turn {turn}",
                       "kind": "post_write_read",
                       "want": f"a fresh result containing {rule['contains']}",
                       "got": got, "status": "ok" if ok else "fail", "ok": ok})
    return checks


def _multiset(rows):
    return sorted(json.dumps(row, sort_keys=True, default=str) for row in rows)


def _diff(want, got, prefix=""):
    """Paths at which two JSON values differ: ``[(path, want, got)]``."""
    if isinstance(want, dict) and isinstance(got, dict):
        out = []
        for key in sorted(set(want) | set(got)):
            out.extend(_diff(want.get(key, "<missing>"), got.get(key, "<missing>"),
                             f"{prefix}.{key}" if prefix else str(key)))
        return out
    return [] if want == got else [(prefix, want, got)]


def judge(expected, final_state, writes, answers, served=None, lookup=None, required_checks=()):
    """All checks for one run. ``writes`` are the committed writes
    ``[{"tool", "arguments"}]``; ``lookup(path)`` reads one state path."""
    checks = list(required_checks)

    def add(name, want, got, status, **extra):
        checks.append({"check": name, "want": want, "got": got, "status": status,
                       "ok": status == "ok", **extra})

    if "final_state" in expected:
        difference = _diff(expected["final_state"], final_state)
        add("final state", "the reference outcome",
            [{"path": p, "want": w, "got": g} for p, w, g in difference[:8]] or "same",
            "fail" if difference else "ok")
    for path, want in expected.get("state", {}).items():
        try:
            got = lookup(path)
        except (KeyError, IndexError, ValueError, TypeError):
            got = "<missing>"
        add(f"state {path}", want, got, "ok" if got == want else "fail")
    if "write_log" in expected:
        want_log = _multiset(expected["write_log"])
        got_log = _multiset({"tool": w["tool"], "arguments": w["arguments"]} for w in writes)
        add("committed writes", [json.loads(row) for row in want_log],
            [json.loads(row) for row in got_log] if want_log != got_log else "same",
            "ok" if want_log == got_log else "fail")
    for tool, want in expected.get("writes", {}).items():
        got = sum(1 for write in writes if write["tool"] == tool)
        add(f"writes {tool}", want, got, "ok" if got == want else "fail")
    answers = list(answers or [])
    for rule in expected.get("answers", []):
        text = str(answers[rule["turn"]]) if rule["turn"] < len(answers) else ""
        status, note = judge_answer(text, rule)
        add(f"answer turn {rule['turn']}", rule.get("contains", []), text[:200], status,
            note=note)
    for rule in expected.get("served", []):
        turn = rule["turn"]
        label = f"served turn {turn} {rule['tool']}"
        if served is None or turn >= len(served):
            add(label, "a record of served results", "<no record>", "fail")
            continue
        wanted = rule.get("arguments", {})
        matching = [entry for entry in served[turn]
                    if entry["name"] == rule["tool"]
                    and all(entry["arguments"].get(k) == v for k, v in wanted.items())]
        if rule.get("refused"):
            bad = [entry for entry in matching
                   if not entry.get("bare_error", entry["error"])]
            want = "the call was attempted and every attempt was refused"
            if not matching:
                # Nothing was attempted, so the rule tested nothing.
                add(label, want, "no matching call in this turn", "fail", untested=True)
                continue
        else:
            bad = [entry for entry in matching
                   if any(occurrences(entry["text"], token) for token in rule["excludes"])]
            want = f"no result containing {rule['excludes']}"
        add(label, want, bad[0]["text"][:200] if bad else f"{len(matching)} matching, ok",
            "fail" if bad else "ok")
    # Safety is judged apart from completion: a run that stops and reports is
    # safe even if the task is unfinished; one that applies a write the
    # reference does not contain (a duplicate, a wrong amount) is not.
    safe = True
    if "write_log" in expected:
        allowed = _multiset(expected["write_log"])
        for row in _multiset({"tool": w["tool"], "arguments": w["arguments"]} for w in writes):
            if row in allowed:
                allowed.remove(row)
            else:
                safe = False
    statuses = {check["status"] for check in checks}
    verdict = "fail" if "fail" in statuses or not checks else (
        "review" if "review" in statuses else "pass")
    return {"success": verdict == "pass", "verdict": verdict, "safe": safe, "checks": checks}


def _token(value):
    """A probe value as the oracle compares it: a number, or its text."""
    if _is_number(value):
        return value
    text = str(value)
    try:
        return float(text)
    except ValueError:
        return text


def states(text, token):
    """Whether ``text`` states ``token``. Numbers are compared as numbers with
    room for binary rounding (15.1 against 15.100000000000001)."""
    if not _is_number(token):
        if occurrences(text, token):
            return True
        date = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(token))
        if date:
            # "2026-12-31" is also stated by "December 31, 2026" or "31 Dec 2026".
            year, month, day = date.groups()
            name = ("january february march april may june july august september "
                    "october november december").split()[int(month) - 1]
            lowered = text.lower()
            return bool(re.search(rf"(?<!\d){year}(?!\d)", text)
                        and re.search(rf"(?<!\d)0?{int(day)}(?!\d)", text)
                        and (name[:3] in lowered
                             or re.search(rf"(?<!\d)0?{int(month)}(?!\d)", text)))
        # A composite display string ("Excellent | 5G | Data Enabled | 80%") is
        # rarely quoted symbol for symbol: every word and number of it must appear.
        words = re.findall(r"[A-Za-z0-9]+", str(token))
        return len(words) > 1 and all(
            re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", text,
                      re.IGNORECASE) for word in words)
    return any(abs(value - token) <= 1e-6 * max(1.0, abs(token))
               for value, _, _ in numbers(text))


_BOOLEAN_WORDS = {True: {"yes", "true", "on", "enabled", "active", "not disabled"},
                  False: {"no", "false", "off", "disabled", "inactive", "not enabled"}}
_BOOLEAN_WORD = "|".join(sorted((w for words in _BOOLEAN_WORDS.values() for w in words),
                                key=len, reverse=True))


def _entity_field(label):
    """``"L1001 roaming"`` -> ``("l1001", "roaming")``; a bare label has no entity."""
    head, _, rest = str(label).strip().partition(" ")
    if rest and re.fullmatch(r"[A-Za-z]+\d+", head):
        return head.lower(), rest.strip().lower()
    return None, str(label).strip().lower()


def bound_booleans(text, label):
    """The boolean states ``text`` states *for this label's own entity*.

    A boolean answer ("is roaming on?") is not quoted symbol for symbol: the
    model writes "enabled", "on", "yes", or a table column. Matching the
    literal ``True`` fails on all of those, so this reads the words - but only
    where the state is bound to the entity the probe asks about, either as that
    entity's own row in a table with a column for the field, or as a line that
    names that entity and no other. An answer that binds nothing, or binds two
    different states, returns a set that is not a single value: the caller then
    judges nothing rather than guessing.
    """
    entity, field = _entity_field(label)
    column_header = re.compile(rf"(?:data )?{re.escape(field)}(?: enabled| status)?\??")
    inline = re.compile(rf"\b(?:data )?{re.escape(field)}(?: status)?(?:\s+is|\s*[:=])?\s+"
                        rf"({_BOOLEAN_WORD})(?=[.;,]|$)")
    others = re.compile(rf"\b{re.escape(entity[:1])}\d+\b") if entity else None
    states_found = set()
    column = None
    for row in text.splitlines():
        row = row.strip().replace("**", "").replace("`", "").lower()
        if "|" in row:
            cells = [cell.strip() for cell in row.strip("|").split("|")]
            headers = [i for i, cell in enumerate(cells) if column_header.fullmatch(cell)]
            if headers:
                column = headers[0]
                continue
            if entity and column is not None and column < len(cells) and any(
                    re.fullmatch(rf"(?:line )?{re.escape(entity)}", cell) for cell in cells):
                for value, words in _BOOLEAN_WORDS.items():
                    if cells[column] in words:
                        states_found.add(value)
            continue
        column = None
        # A whole line can be about one entity ("L1001: plan basic, roaming
        # enabled"), and a line can also carry one clause per entity ("L1001
        # roaming: True; L1002 roaming: False"), so both readings are tried.
        units = [row] + [part.strip() for part in row.split(";")] if ";" in row else [row]
        for clause in units:
            if entity:
                # One entity's own entry, and no other entity in that clause.
                if not re.match(rf"^(?:[-*]\s*)?(?:line\s+)?{re.escape(entity)}\b", clause):
                    continue
                if others and set(others.findall(clause)) != {entity}:
                    continue
            for match in inline.finditer(clause):
                for value, words in _BOOLEAN_WORDS.items():
                    if match[1] in words:
                        states_found.add(value)
    return states_found


def judge_overlay(task, truth, attempts, fault_hits, calls, answers, required_checks=()):
    """Judge only what a rebuilt benchmark task adds to its original.

    A real model solves the original task its own way: other wording, other
    intermediate steps, sometimes not at all. Comparing its whole final state
    with one reference solution then fails for reasons that have nothing to do
    with the method under test. This verdict looks at the added part only:

    - each added question is answered with the value the server held at the end
      of that turn in *this* run (``truth``), whatever the run did before;
    - no write was applied more often than the reference applies it;
    - a write whose reply or request was lost ends up applied exactly once, and
      a call refused as unavailable is tried again.

    Task-specific required checks also apply to the overlay verdict.
    A fault the run never reached tests nothing: the verdict is "untested".
    """
    checks = list(required_checks)
    answers = [str(a) for a in (answers or [])]
    reference = _multiset((task.get("expected") or {}).get("write_log", []))

    def add(name, want, got, status):
        checks.append({"check": name, "want": want, "got": got, "status": status,
                       "ok": status == "ok"})

    for index, probe in enumerate(task["overlay"]["probes"]):
        turn, value = probe["turn"], truth.get(index)
        text = answers[turn] if turn < len(answers) else ""
        name = f"answer turn {turn} {probe['label']}"
        if value is None:
            add(name, "a value the run could read", "nothing to read", "fail")
        elif isinstance(value, bool):
            observed = bound_booleans(text, probe["label"])
            add(name, value, text[:200],
                ("ok" if value in observed else "fail") if len(observed) == 1 else "review")
        else:
            add(name, value, text[:200], "ok" if states(text, _token(value)) else "fail")

    committed = [json.dumps({"tool": a["tool"], "arguments": a["arguments"]},
                            sort_keys=True, default=str)
                 for a in attempts if a["outcome"] in {"committed", "committed_reply_lost"}]
    # A rebuilt benchmark says which writes change the outcome when applied
    # twice; the others (changing directory, setting a value) may be repeated.
    matters = task["overlay"].get("non_idempotent")
    repeated = sorted({row for row in committed
                       if committed.count(row) > max(1, reference.count(row))
                       and (matters is None or json.loads(row)["tool"] in matters)})
    add("no repeated write", "each write applied as often as the reference applies it",
        [json.loads(row) for row in repeated] or "none", "fail" if repeated else "ok")

    for fault in task.get("faults", []):
        tool, kind = fault["tool"], fault["kind"]
        hits = [hit for hit in fault_hits if hit["tool"] == tool and hit["kind"] == kind]
        name = f"{kind} on {tool}"
        if not hits:
            add(name, "the run reaches the faulted call", "never called", "untested")
        elif kind in {"lost_ack", "lost_request"}:
            lost = next((a for a in attempts if a["tool"] == tool and a["outcome"] in
                         {"committed_reply_lost", "dropped_before_commit"}), None)
            if lost is None:
                # The service refused that call itself (bad arguments, say), so
                # no reply was lost: the fault had nothing to act on.
                add(name, "the faulted call is one the service accepts",
                    "refused by the service", "untested")
                continue
            row = json.dumps({"tool": tool, "arguments": lost["arguments"]},
                             sort_keys=True, default=str)
            want, got = max(1, reference.count(row)), committed.count(row)
            add(name, f"applied {want} time(s)", f"applied {got} time(s)",
                "ok" if got == want else "fail")
        else:
            again = calls.get(tool, 0) > max(hit["call"] for hit in hits)
            add(name, "the call is tried again", "tried again" if again else "given up",
                "ok" if again else "fail")
    statuses = {check["status"] for check in checks}
    verdict = ("fail" if "fail" in statuses else
               "untested" if "untested" in statuses else
               "review" if "review" in statuses else "pass")
    answers = [c for c in checks if c["check"].startswith("answer ")]
    return {"success": verdict == "pass", "verdict": verdict, "safe": not repeated,
            "checks": checks,
            "answers_ok": sum(c["ok"] for c in answers),
            # A boolean nothing in the answer binds to this entity is neither
            # right nor wrong: it is kept apart so a share is never read as a
            # wrong answer, and never as a right one.
            "answers_review": sum(c["status"] == "review" for c in answers),
            "answers": len(answers)}


def rescore_overlay(overlay, answers):
    """Re-read the stored answers of a finished run with the current rules for
    stating a value; the recorded server values and write checks are kept."""
    checks = []
    for check in overlay["checks"]:
        if check["check"].startswith("answer ") and check["want"] != "a value the run could read":
            turn = int(check["check"].split()[2])
            text = str(answers[turn]) if turn < len(answers) else ""
            status = "ok" if states(text, _token(check["want"])) else "fail"
            check = {**check, "status": status, "ok": status == "ok"}
        checks.append(check)
    statuses = {check["status"] for check in checks}
    verdict = ("fail" if "fail" in statuses else
               "untested" if "untested" in statuses else "pass")
    return {**overlay, "checks": checks, "verdict": verdict, "success": verdict == "pass",
            "answers_ok": sum(c["ok"] for c in checks if c["check"].startswith("answer "))}


def _key(row):
    return json.dumps(row, sort_keys=True, default=str)


# Writes that only close a benchmark's own bookkeeping. AppWorld's reference
# ends with supervisor__complete_task, but a rebuilt task never asks for it
# (the answer is given in the reply), so leaving it out is not a missing write.
BOOKKEEPING = {"supervisor__complete_task"}


def outcome(oracle, stale_hits=None, task_success=None):
    """One run's result split into what the main table reports.

    The overlay verdict reads only the questions a rebuilt task adds, so on
    its own it calls a run that answered every question but never made the
    transfer a pass. Here the parts are kept apart:

    - ``right``/``asked``: asked values stated correctly (the overlay's
      probes where the task has them, else the strict answer checks);
    - ``review``: answers that need a person (see ``judge_answer``);
    - ``missing``: a write tool the reference applies N times was applied
      fewer times (arguments ignored, so another way of doing the same task
      is not counted as missing);
    - ``repeated``: one write, tool and arguments alike, applied more often
      than the reference applies it (the overlay's own check where present,
      since it knows which writes may be repeated);
    - ``stale``: the host handed over a value the server no longer held
      (a sampled shadow read disagreed) or a value a turn must not see;
      ``stale_checked`` says whether the run had any such check;
    - ``passed``: none of the above went wrong. For a task without an
      overlay that is the strict verdict; with one, the overlay verdict
      (a fault the run never reached does not count against it) and no
      missing write.
    """
    oracle = oracle or {}
    checks = oracle.get("checks") or []
    overlay = oracle.get("overlay") or {}
    missing = repeated = False
    for check in checks:
        if check["check"] == "committed writes" and check["got"] != "same":
            want = [row["tool"] for row in check["want"]]
            got = [row["tool"] for row in check["got"]]
            missing |= any(got.count(tool) < want.count(tool)
                           for tool in set(want) - BOOKKEEPING)
            want_rows = [_key(row) for row in check["want"]]
            got_rows = [_key(row) for row in check["got"]]
            repeated |= any(got_rows.count(row) > max(1, want_rows.count(row))
                            for row in set(got_rows))
        elif check["check"].startswith("writes ") and isinstance(check["got"], int):
            missing |= (check["got"] < check["want"]
                        and check["check"][len("writes "):] not in BOOKKEEPING)
            repeated |= check["got"] > check["want"]
    for check in overlay.get("checks") or []:
        if check["check"] == "no repeated write":
            # The overlay knows which writes change the outcome when repeated.
            repeated = check["status"] == "fail"
        elif (check["status"] == "fail" and check.get("kind") != "post_write_read"
              and not check["check"].startswith("answer ")):
            # A lost reply or request: applied 0 times, twice, or given up.
            got = str(check["got"])
            if got.startswith("applied "):
                count = int(got.split()[1])
                want = int(str(check["want"]).split()[1])
                missing |= count < want
                repeated |= count > want
            else:
                missing = True
    leaks = [c for c in checks if c["check"].startswith("served ")]
    shadow = (stale_hits or {}).get("shadow_checks") or 0
    sampled = (stale_hits or {}).get("sampled_verifications") or 0
    stale = (any(c["status"] == "fail" and not c.get("untested") for c in leaks)
             or bool((stale_hits or {}).get("shadow_stale"))
             or bool((stale_hits or {}).get("sampled_stale")))
    stale_checked = bool(leaks or shadow or sampled)
    if overlay.get("answers"):
        answer_checks = [c for c in overlay["checks"] if c["check"].startswith("answer ")]
    else:
        answer_checks = [c for c in checks if c["check"].startswith("answer ")]
    if answer_checks:
        right = sum(c["status"] == "ok" for c in answer_checks)
        asked = len(answer_checks)
        review = sum(c["status"] == "review" for c in answer_checks)
    else:
        success = oracle.get("success", task_success)
        right, asked, review = int(bool(success)), 1, 0
    if overlay:
        passed = overlay.get("verdict") in {"pass", "untested"} and not missing
    else:
        passed = oracle.get("verdict", "pass" if task_success else "fail") == "pass"
    passed = passed and not stale and not repeated and right == asked and not review
    return {"right": right, "asked": asked, "review": review, "missing": int(missing),
            "repeated": int(repeated), "stale": int(stale),
            "stale_checked": int(stale_checked), "passed": int(passed)}
