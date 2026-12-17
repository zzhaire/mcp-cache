"""Decision-time publication and duplicate-result references for the Ours arm.

Pure functions only: no network, no model, no filesystem access. ``run.py``
calls them inside the decision loop, and ``test_publish.py`` exercises them
directly. Publication never bypasses the Runtime validity contract: scope,
auth epoch, data epoch and TTL are re-checked at decision time.
"""
import copy
import hashlib
import json
import re

from exp_core.redaction import SECRET_KEYS, redact


# The sentence the runner says in front of the published replacement list.
# One copy, because the runner writes the block, the simulator and two tests
# parse it back out, and all four have to agree: when the wording lived in
# three places, adding a clause here silently turned off the simulator's and
# the tests' parsing instead of failing loudly.
REPLACEMENTS_PREFACE = (
    "Reads the host still holds a current result for; use these instead of "
    "calling the tool again (they do not replace any requested action). "
    "'values' are the result's fields, without those listed under _omitted; "
    "'shown_earlier' means the result is in this conversation and still "
    "current. Answer from them as you would from a tool result: do not say "
    "where a value came from, and do not explain why you did not call the "
    "tool:\n")


def _json_bytes(value):
    return len(json.dumps(value, default=str).encode())


def collect_results(runtime, scope, budget_bytes):
    """Collect read results that are valid for the next decision.

    Returns ``(items, used_bytes, identities)`` where each item is
    ``{"name", "arguments", "result"}``. Results are ordered by identity so the
    same state publishes identical bytes; the first item that would exceed the
    remaining budget stops collection instead of silently overspending.
    """
    if budget_bytes <= 0:
        return [], 0, []
    if _scheduled(runtime):
        valid = sorted(runtime.iter_valid_reads())
        items, identities, used = [], [], 0
        for identity, value in valid:
            result_scope, name, arguments = json.loads(identity)
            if result_scope != scope or not publishable(value):
                continue
            item = {"name": name, "arguments": _arguments(arguments),
                    "result": redact(copy.deepcopy(value))}
            size = _json_bytes(item)
            if used + size > budget_bytes:
                break
            items.append(item)
            identities.append(identity)
            used += size
        return items, used, identities
    keys = sorted(runtime.results, key=lambda key: (key[2], key[0], key[1]))
    items, identities, used = [], [], 0
    for key in keys:
        auth_epoch, data_epoch, identity = key
        if auth_epoch != runtime.auth_epoch or data_epoch != runtime.data_epoch:
            continue
        expiry, value = runtime.results[key]
        if runtime.clock() >= expiry:
            continue
        result_scope, name, arguments = json.loads(identity)
        if result_scope != scope or not publishable(value):
            continue
        item = {"name": name, "arguments": _arguments(arguments),
                "result": redact(copy.deepcopy(value))}
        size = _json_bytes(item)
        if used + size > budget_bytes:
            break
        items.append(item)
        identities.append(key)
        used += size
    return items, used, identities


def _scalar(value):
    return value is None or isinstance(value, (str, int, float, bool))


def key_values(value, max_bytes):
    """The key values of a read result, small enough to restate in the context.

    A record keeps its scalar fields; a list keeps its records the same way.
    What does not fit in ``max_bytes`` is left out and named, so the model can
    tell a complete summary from one that needs the tool again. A single value
    larger than ``max_bytes`` (a long text) is left out on its own, before the
    other fields are, so it does not push out the short ones next to it. Values
    are never cut short: a truncated text would read as the whole one.
    """
    if _scalar(value):
        return value if _json_bytes(value) <= max_bytes else {"_omitted": ["value"]}
    if isinstance(value, dict):
        # Nested records are flattened into paths ("balance.amount",
        # "items[0].title") so the values inside them can be kept too; real
        # tool results are rarely flat. Fields in their order, as long as they
        # fit; a field that does not fit (a long text) is skipped and the
        # shorter ones after it still go in.
        kept, used, omitted = {}, 2, []
        for path, item in _leaves(value):
            cost = _json_bytes({path: item})  # its "key": value and a ", " in place of {}
            if used + cost <= max_bytes:
                kept[path] = item
                used += cost
            else:
                omitted.append(path)

        def summary():
            return ({**kept, "_omitted": _names(_grouped(omitted), max_bytes)}
                    if omitted else kept)
        # The names of what is left out count against the cap too.
        while kept and _json_bytes(summary()) > max_bytes:
            omitted.append(kept.popitem()[0])
        return summary()
    if isinstance(value, (list, tuple)):
        rows = [key_values(row, max_bytes) for row in value]
        if _json_bytes(rows) <= max_bytes:
            return rows
        # As many whole rows as fit, in order; the rest are named as left out,
        # so a partial list never reads as the whole one.
        kept = []
        for index, row in enumerate(rows):
            trial = {"rows": kept + [row], "count": len(rows),
                     "_omitted": [f"rows {index + 2}-{len(rows)}"]}
            if _json_bytes(trial) > max_bytes:
                break
            kept.append(row)
        if not kept:
            return {"count": len(rows), "_omitted": ["rows"]}
        return {"rows": kept, "count": len(rows),
                "_omitted": [f"rows {len(kept) + 1}-{len(rows)}"]}
    return {"_omitted": ["value"]}


def _leaves(value, prefix=""):
    """(path, value) of every scalar in a record, and of every list of
    scalars as a whole, in order: {"a": {"b": 1}, "c": [{"d": 2}]} gives
    ("a.b", 1) and ("c[0].d", 2)."""
    if isinstance(value, dict):
        if not value and prefix:
            yield prefix, {}
        for key, item in value.items():
            yield from _leaves(item, f"{prefix}.{key}" if prefix else str(key))
    elif isinstance(value, (list, tuple)):
        if all(_scalar(item) for item in value):
            yield prefix or "value", list(value)
        else:
            for index, item in enumerate(value):
                yield from _leaves(item, f"{prefix}[{index}]")
    elif _scalar(value):
        yield prefix or "value", value
    else:
        yield prefix or "value", str(value)


def _grouped(paths):
    """Omitted paths with list positions folded ("items[3].title" ->
    "items[].title"), each once, in order: a long list left out is named by
    its fields, not row by row."""
    seen, out = set(), []
    for path in paths:
        name = re.sub(r"\[\d+\]", "[]", path)
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _names(names, max_bytes):
    """The sorted names of omitted fields, as many as fit in ``max_bytes``; the
    rest are counted ("+12 more")."""
    names = sorted(names)
    if _json_bytes({"_omitted": names}) <= max_bytes:
        return names
    # Room for the names and for the "+N more" note that ends the list.
    used, listed = _json_bytes({"_omitted": [f"+{len(names)} more"]}), []
    for name in names:
        cost = _json_bytes(name) + 2  # and its ", "
        if used + cost > max_bytes:
            break
        listed.append(name)
        used += cost
    return listed + [f"+{len(names) - len(listed)} more"]


def _arguments(arguments):
    """The published form of a call's arguments.

    ``redact`` turns a secret's value into ``[redacted]``. That is right for
    the audit log, and wrong in the block: a model that reads
    ``password: [redacted]`` concludes it holds no usable credential and stops,
    even though the host holds the session and would answer the sign-in from
    M3 without a request. Measured on recon-appworld-287e338_1-combo, where
    exactly that reasoning cost the only failed case of the 12-example table -
    the agent said it "did not call the Spotify tools without signing in"
    while the block in front of it already carried another agent's reads.
    So the secret arguments are dropped rather than shown as placeholders,
    and the block says who holds them instead.
    """
    shown = redact(copy.deepcopy(arguments))
    if not isinstance(shown, dict):
        return shown
    secret = sorted(key for key in shown if key.lower() in SECRET_KEYS)
    if not secret:
        return shown
    kept = {key: value for key, value in shown.items() if key not in secret}
    kept["_credentials"] = ("held by the host (" + ", ".join(secret)
                            + "); make the call without them and it is authorised")
    return kept


def _has_secret(value):
    """Whether a read result carries a credential anywhere inside it.

    ``redact`` replaces such a value with ``[redacted]``. In the audit log that
    is right. In the published block it is worse than publishing nothing: the
    model reads ``password: [redacted]``, concludes it holds no usable
    credential and stops - measured on recon-appworld-60d0b5b_2-combo, where
    three of the five answers came back as "I couldn't get your Venmo balance
    ... the password is shown only as [redacted]" while the plain arm, which
    read the passwords itself, answered all five.

    Handing one agent another agent's credential read would also be a second
    cross-agent authorisation channel beside the held session, and a wider one:
    the session store is keyed by the password the caller presented
    (``exp_core/access.py``), so a credential the host passes on is a credential
    the next agent can use anywhere. So these reads stay in the store - the
    same agent re-asking is still answered from it - and are never published.
    The later agent reads the passwords itself (one request) and its sign-in is
    then answered from the held session.
    """
    if isinstance(value, dict):
        return any(key.lower() in SECRET_KEYS or _has_secret(item)
                   for key, item in value.items())
    if isinstance(value, list):
        return any(_has_secret(item) for item in value)
    return False


def publishable(value):
    """Whether a read result may go into the block at all."""
    return not _has_secret(value)


def version_of(value):
    """A short fingerprint of a read result."""
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def ahead_item(name, arguments, value, full_max_bytes=1024, disclose_all=False):
    """The published record of a read the host has just made on its own."""
    return {"call": name, "arguments": _arguments(arguments),
            "values": redact(copy.deepcopy(value) if disclose_all else
                             key_values(copy.deepcopy(value), full_max_bytes))}


def _reference(name, arguments, value, mode="ref_only", full_max_bytes=0):
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"),
                           default=str)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    if mode == "key_values":
        # The values themselves, so the model can go on without calling again;
        # ``version`` identifies the result they were taken from.
        return {"name": name, "arguments": _arguments(arguments),
                "state": "valid", "version": digest[:16],
                "values": redact(key_values(copy.deepcopy(value), full_max_bytes)),
                "note": "current for the published state; fields under _omitted "
                        "are not included here"}
    item = {"name": name, "arguments": _arguments(arguments),
            "state": "valid", "result_ref": digest[:16],
            "note": "result already shown earlier in this conversation; "
                    "valid for the current state"}
    # Scheduler publish.mode: attach the (redacted) result itself.
    if mode == "full" or (mode == "hybrid" and len(canonical.encode()) <= full_max_bytes):
        item["result"] = redact(copy.deepcopy(value))
    return item


def _scheduled(runtime):
    return getattr(runtime, "supports_meta", False)


def _latest_reference(runtime, scope, budget_bytes, store, identity, mode="ref_only",
                      full_max_bytes=0):
    """One reference for exactly one read, or ``(None, 0, None)`` if invalid.

    The returned identity is the tool-call identity the model would produce if
    it repeated that read, so publication accounting and cache-hit attribution
    compare like with like for both data reads and M1 catalog reads.
    """
    key, item = None, None
    if _scheduled(runtime):
        if store == "result":
            found, value = runtime.valid_read(identity)
            result_scope, name, arguments = json.loads(identity)
            if found and result_scope == scope and publishable(value):
                key = identity
                item = _reference(name, arguments, value, mode, full_max_bytes)
        elif store == "catalog":
            found, value = runtime.valid_catalog(identity)
            parsed = json.loads(identity) if found else None
            if (isinstance(parsed, list) and len(parsed) == 2 and parsed[0] == scope
                    and isinstance(parsed[1], dict)):
                arguments = parsed[1]
                key = json.dumps([scope, "api_call", arguments], sort_keys=True)
                item = _reference("api_call", arguments, value, mode, full_max_bytes)
        else:
            raise ValueError(f"unknown latest store {store!r}")
    elif store == "result":
        for candidate in runtime.results:
            if candidate[2] != identity:
                continue
            auth_epoch, data_epoch, _ = candidate
            if auth_epoch != runtime.auth_epoch or data_epoch != runtime.data_epoch:
                continue
            expiry, value = runtime.results[candidate]
            if runtime.clock() >= expiry:
                continue
            result_scope, name, arguments = json.loads(identity)
            if result_scope != scope or not publishable(value):
                continue
            key, item = identity, _reference(name, arguments, value)
            break
    elif store == "catalog":
        for candidate, value in runtime.catalogs.items():
            identity_text, _version, auth_epoch = candidate
            if identity_text != identity or auth_epoch != runtime.auth_epoch:
                continue
            try:
                parsed = json.loads(identity_text)
            except (TypeError, ValueError):
                continue
            if not (isinstance(parsed, list) and len(parsed) == 2):
                continue
            result_scope, arguments = parsed
            if result_scope != scope or not isinstance(arguments, dict):
                continue
            # Catalog reads are reached through the adapter's api_call tool.
            key = json.dumps([scope, "api_call", arguments], sort_keys=True)
            item = _reference("api_call", arguments, value)
            break
    else:
        raise ValueError(f"unknown latest store {store!r}")
    if item is None:
        return None, 0, None
    size = _json_bytes(item)
    if size > budget_bytes:
        return None, 0, None
    return item, size, key


def collect_references(runtime, scope, budget_bytes, visible, limit=2, latest=None,
                       mode="ref_only", full_max_bytes=0):
    """Publish compact validity references for reads already shown to the model.

    The result content is already in the conversation; repeating it would add
    input tokens without adding information. ``visible`` holds the identities
    whose results the conversation already shows. A reference states that the
    runtime still validates that exact read under the current scope, auth
    epoch, data epoch and TTL, so the agent can restate it instead of calling
    again. Newest reads are published first and the list is capped by both
    ``limit`` and ``budget_bytes``.

    ``latest`` selects exact reads instead: a single ``(store, identity)``
    tuple or an ordered list of them, where ``store`` is ``"result"`` for a
    data read or ``"catalog"`` for an M1 directory read. The caller passes the
    reads it wants re-confirmed, most recent first, and gets one reference per
    read that the runtime still validates.
    """
    if budget_bytes <= 0 or limit <= 0:
        return [], 0, []
    if latest:
        entries = [latest] if isinstance(latest, tuple) else list(latest)
        items, identities, used = [], [], 0
        for store, identity in entries:
            item, size, key = _latest_reference(runtime, scope, budget_bytes, store, identity,
                                                mode, full_max_bytes)
            if item is None:
                continue
            if used + size > budget_bytes:
                break
            items.append(item)
            identities.append(key)
            used += size
            if len(items) >= limit:
                break
        return items, used, identities
    items, identities, used = [], [], 0
    if _scheduled(runtime):
        for identity, value in runtime.iter_valid_reads():
            if identity not in visible:
                continue
            result_scope, name, arguments = json.loads(identity)
            if result_scope != scope or not publishable(value):
                continue
            item = _reference(name, arguments, value, mode, full_max_bytes)
            size = _json_bytes(item)
            if used + size > budget_bytes:
                break
            items.append(item)
            identities.append(identity)
            used += size
            if len(items) >= limit:
                break
        return items, used, identities
    for key in reversed(list(runtime.results)):
        auth_epoch, data_epoch, identity = key
        if identity not in visible:
            continue
        if auth_epoch != runtime.auth_epoch or data_epoch != runtime.data_epoch:
            continue
        expiry, value = runtime.results[key]
        if runtime.clock() >= expiry:
            continue
        result_scope, name, arguments = json.loads(identity)
        if result_scope != scope or not publishable(value):
            continue
        item = _reference(name, arguments, value)
        size = _json_bytes(item)
        if used + size > budget_bytes:
            break
        items.append(item)
        identities.append(identity)
        used += size
        if len(items) >= limit:
            break
    return items, used, identities


def about(arguments, text):
    """Whether ``text`` is about a read: one of the read's argument values
    appears in it as a word of its own. A read without arguments is about
    whatever its tool lists, so it always counts."""
    values = [str(value) for value in arguments.values()
              if isinstance(value, (str, int, float)) and not isinstance(value, bool)]
    if not values:
        return True
    lowered = text.lower()
    return any(re.search(rf"(?<![\w-]){re.escape(value.lower())}(?![\w-])", lowered)
               for value in values)


_FILLER = frozenset(
    "a an and are as at be by for from i in is it its me my of on one or please "
    "tell that the then this to was what which who with you your".split())


def _stem(word, match="v1"):
    """A word without its plural or past ending.

    v1 cuts ed/es/s off words longer than four letters, which treats the two
    forms of one word differently ("rates" -> "rat" but "rate" stays). v2 maps
    both forms to one stem: "rate"/"rates" -> "rat", "currency"/"currencies"
    -> "currency", "list"/"lists"/"listed" -> "list"."""
    if match != "v2":
        return re.sub(r"(ed|es|s)$", "", word) if len(word) > 4 else word
    if len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("sses"):
        word = word[:-2]
    elif word.endswith("es") and word[:-2].endswith(("s", "x", "ch", "sh")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    elif word.endswith("ed") and len(word) > 4:
        word = word[:-2]
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def clauses(text, match="v1"):
    """The parts of a user message, each as the set of its content words.

    A message asks for several things at once ("Move 100 ... Then tell me the
    balance of every account that belongs to me"); one part of it returning in
    a later message is what tells the host the same reads are wanted again.
    Words are lower-cased and lose a plural or past ending, so "lists" and
    "listed" count as one word (``_stem``). Parts with fewer than three
    content words say too little to be recognised and are dropped."""
    parts = []
    for part in re.split(r"[.;:,?!\n]| and | then ", text.lower()):
        words = frozenset(_stem(word, match)
                          for word in re.findall(r"[\w-]+", part)) - _FILLER
        if len(words) >= 3:
            parts.append(words)
    return parts


def recalls(asked_with, text, threshold=0.6, match="v1"):
    """Whether ``text`` repeats a part of a message the read was asked under:
    two parts match when they share most of their content words (Jaccard)."""
    now = clauses(text, match)
    return any(len(old & new) / len(old | new) >= threshold
               for old in asked_with for new in now)


def _plurals(name):
    """The plural of a one-word argument name: account -> accounts,
    currency -> currencies, box -> boxes. Other names have none."""
    name = name.lower()
    if not name.isalpha() or len(name) < 3:
        return ()
    if name.endswith("y") and name[-2] not in "aeiou":
        return (name[:-1] + "ies",)
    if name.endswith(("s", "x", "ch", "sh")):
        return (name + "es",)
    return (name + "s",)


def names_kind(arguments, text):
    """Whether ``text`` asks about a kind of thing a read is one of: it uses
    the plural of one of the read's argument names ("which of my accounts
    holds the most" for a read with ``account=...``)."""
    lowered = text.lower()
    return any(re.search(rf"(?<![\w-]){plural}(?![\w-])", lowered)
               for name in arguments for plural in _plurals(str(name)))


def related(arguments, text, asked_with=(), match="v1"):
    """0 when ``text`` names the read (``about``), 1 when it repeats a part of
    a message the read was asked under, None when neither.

    With ``match="v2"`` a message that uses the plural of one of the read's
    argument names (``names_kind``) also counts as 1."""
    if about(arguments, text):
        return 0
    if recalls(asked_with, text, match=match):
        return 1
    if match == "v2" and names_kind(arguments, text):
        return 1
    return None


def collect_replacements(runtime, scope, budget_bytes, shown_this_turn, visible, limit=12,
                         full_max_bytes=1024, question=None, history=None, order="recent",
                         match="v1", disclose_all=False):
    """Publish only what can stand in for a call.

    A read made in the current turn has just been handed to the model as a
    tool result; saying it again adds bytes and replaces nothing, so it is
    left out (``shown_this_turn``). Every other read the runtime still
    validates is one the model would otherwise have to ask for again:

    - its result is still in the conversation from an earlier turn
      (``visible``): a short "still valid" reference is enough;
    - its result is not in this conversation at all - the history was
      compacted, or another agent on this host made the read: the key values
      themselves are published.

    With ``question`` (the current user message), only reads that message is
    about are published (``about``). With ``history`` as well (identity ->
    ``{"asked_with": [...]}``), a read also counts when the message repeats a
    part of a message it was asked under before; reads the message names come
    first.

    Newest reads first, capped by ``limit`` and ``budget_bytes``; with
    ``order="hits"``, within the same relevance the reads the agents have hit
    most often come first (newest first among equal counts), so when the cap
    is reached it is the least used reads that are left out. Validity is
    the runtime's own (scope, authorization, data state, TTL): nothing is
    published that a repeated call would not be answered with from the cache.
    """
    if (not disclose_all and (budget_bytes <= 0 or limit <= 0)) or not _scheduled(runtime):
        return [], 0, []
    items, identities, used = [], [], 0
    candidates = []
    for identity, value in runtime.iter_valid_reads():
        if identity in shown_this_turn:
            continue
        result_scope, name, arguments = json.loads(identity)
        if result_scope not in ({scope} if isinstance(scope, str) else scope):
            continue
        if not publishable(value):
            continue
        rank = 0
        if not disclose_all and question is not None and history is None and not about(arguments, question):
            continue
        if not disclose_all and question is not None and history is not None:
            rank = related(arguments, question,
                           (history.get(identity) or {}).get("asked_with", ()), match=match)
            if rank is None:
                continue
        candidates.append((rank, identity, value, name, arguments))
    hits = getattr(runtime, "hits_of", None)
    if order == "hits" and hits is not None:
        candidates.sort(key=lambda candidate: (candidate[0], -hits(candidate[1])))
    else:
        candidates.sort(key=lambda candidate: candidate[0])  # stable: newest first within a rank
    for _, identity, value, name, arguments in candidates:
        # One short record per read; what the fields mean is said once, in the
        # sentence the runner puts in front of the list.
        item = {"call": name, "arguments": _arguments(arguments)}
        # ``visible`` may map an identity to the version the conversation shows:
        # a pointer is right only while that is the version the host holds.
        shown = visible.get(identity) if isinstance(visible, dict) else (
            True if identity in visible else None)
        if disclose_all:
            item["values"] = redact(copy.deepcopy(value))
        elif shown is True or (shown is not None and shown == version_of(value)):
            item["shown_earlier"] = True
        else:
            item["values"] = redact(key_values(copy.deepcopy(value), full_max_bytes))
        size = _json_bytes(item)
        if not disclose_all and used + size > budget_bytes:
            break
        items.append(item)
        identities.append(identity)
        used += size
        if not disclose_all and len(items) >= limit:
            break
    return items, used, identities


def _named(arguments, text):
    """Whether ``text`` names everything a read is about: each string argument
    appears in it as a word of its own. A read without arguments names nothing."""
    words = [value for value in arguments.values() if isinstance(value, str)]
    if not words or len(words) != len(arguments):
        return False
    lowered = text.lower()
    return all(re.search(rf"(?<![\w-]){re.escape(word.lower())}(?![\w-])", lowered)
               for word in words)


_RECHECK = re.compile(r"(?<![\w-])(again|current values?|latest|re-?check)(?![\w-])", re.I)


def asks_recheck(text):
    """Whether the user's message asks for values to be looked up anew ("check
    again", "the current values", "the latest"). "current" alone does not count:
    "the current directory" names a place, not a request to read again."""
    return _RECHECK.search(text) is not None


def choose_prefetch(history, text, turn, is_valid, limit, follow=True, match="v1",
                    recall_limit=None):
    """The reads worth making before the model decides: ``[identity]``.

    ``history`` maps a read's identity to ``{"name", "arguments", "asked",
    "fetched"}`` - the last turn the agent asked for it and the last turn the
    host fetched it ahead. A read is chosen when the host holds no current
    result for it and either the user's message names what it reads, or the
    agent asked for it in the preceding turn (a value being followed). A read
    fetched ahead last turn stays followed for one more turn, no longer: one
    the agent stopped asking about is dropped. Named reads come first, then
    the most recently asked; at most ``limit``.

    A read also counts as named when the message repeats a part of a message
    it was asked under before (``recalls``). With ``follow`` off, a read is
    not repeated just because the agent made it in the preceding turn.

    With ``recall_limit`` set, the reads chosen for any reason but the message
    naming their arguments (it repeats an earlier message, or the agent read
    them in this or the preceding turn) are kept only when nothing is named,
    and then at most ``recall_limit`` of them. A message that restates a
    whole task, as one handed to another agent does, repeats many earlier
    parts; in reference replays most of what that chose went unused.
    """
    chosen = []
    for identity, record in history.items():
        if is_valid(identity):
            continue
        named = (_named(record["arguments"], text)
                 or recalls(record.get("asked_with", ()), text, match=match))
        followed = follow and (record["asked"] == turn - 1 or (
            record["fetched"] == turn - 1 and record["asked"] == turn - 2))
        if named or followed or record["asked"] == turn:
            chosen.append((not named, -record["asked"], identity))
    picked = [identity for _, _, identity in sorted(chosen)[:max(0, limit)]]
    if recall_limit is None:
        return picked
    by_name = [identity for identity in picked
               if _named(history[identity]["arguments"], text)]
    if by_name:
        return by_name
    return picked[:max(0, recall_limit)]


def _mentioned(arguments, text):
    """Like ``_named``, but whole numbers count too ("song 6" mentions
    ``song_id: 6``). Looser, so it only decides what stops being vouched for,
    where a wrong match costs one read, not what is fetched ahead."""
    values = [value for value in arguments.values()
              if isinstance(value, str) or (isinstance(value, int)
                                            and not isinstance(value, bool))]
    if not values or len(values) != len(arguments):
        return False
    lowered = text.lower()
    return all(re.search(rf"(?<![\w.-]){re.escape(str(value).lower())}(?![\w-]|\.\d)", lowered)
               for value in values)


def reasked(history, text, turn, match="v1"):
    """Reads of an earlier turn that the user's new message asks about again:
    it mentions everything they read, or repeats a part of a message they were
    asked under. ``[identity]``.

    An explicit recheck also invalidates reads eligible for publication under
    this question. In particular, argument-free reads are always eligible:
    refreshing only lexical matches would still publish their old values.
    This may renew extra reads, but does not renew same-turn results.
    """
    explicit = asks_recheck(text)
    return [identity for identity, record in history.items()
            if record["asked"] < turn
            and (_mentioned(record["arguments"], text)
                 or recalls(record.get("asked_with", ()), text, match=match)
                 or (explicit and related(record["arguments"], text,
                                          record.get("asked_with", ()),
                                          match=match) is not None))]


def describe_failure(record):
    """One runtime-written sentence about a failed/uncertain operation.

    It names the tool and when it was tried but does not repeat the literal
    arguments: showing the verbatim failed call can make a model re-emit it.
    """
    request = record.get("request") or {}
    step = record.get("_step")
    when = f" at decision step {step}" if step is not None else ""
    if record.get("state") == "uncertain":
        return (f"A write through tool '{request.get('name')}'{when} got no confirmed "
                "outcome; it may or may not have taken effect. Check the resulting "
                "state before trying it again.")
    failure = record.get("failure")
    head = (f"A call to tool '{request.get('name')}'{when} failed with "
            f"'{record.get('error_code')}'")
    executed = "" if record.get("outcome") != "not_executed" else " and was not executed"
    if getattr(failure, "retryable", False):
        # Rate limits, timeouts and the like: saying "it will fail again" would be false.
        return head + executed + ". The failure was temporary; the same request may succeed later."
    return (head + executed + ". The state it depends on has not changed since, so the "
            "same request would fail again.")


def collect_completed_writes(runtime, operation_ids, limit=12, budget_bytes=None, notes=None, shown=None):
    """Writes another decision maker completed through this host: ``[item]``.

    ``operation_ids`` are the operations the current decision maker did not
    make itself (its own are in its conversation). A session that takes over
    from another has no other way to learn that part of the request is done;
    without it the write is made twice. Only the request is given, never the
    result. When there are more than fit, the most recent are kept (what was
    done last is what a hand-over is most likely about); they are listed
    oldest first. ``notes`` maps an operation id to fields added to its item
    (when it was done), so the reader can tell a hand-over from an old action.
    """
    done = getattr(runtime, "operation_done", None)
    if done is None or limit <= 0:
        return []
    records = runtime.operations
    chosen = sorted((records[key].get("created_at", 0), str(key)) for key in operation_ids
                    if key in records and done(records[key]))
    items, used = [], 0
    for _, key in reversed(chosen):
        request = records[key].get("request") or {}
        item = {"name": request.get("name"),
                "arguments": redact(copy.deepcopy(request.get("arguments"))),
                "state": "completed", **((notes or {}).get(key) or {})}
        size = _json_bytes(item)
        if budget_bytes is not None and used + size > budget_bytes:
            break
        # Keep the same most-recent window; suppression must not page in
        # older writes. Internal operation IDs never enter the model message.
        items.append((key, item))
        used += size
        if len(items) >= limit:
            break
    result = []
    for key, item in reversed(items):
        version = (key, json.dumps(item, default=str, sort_keys=True))
        if shown is not None:
            if version in shown:
                continue
            shown.add(version)
        result.append(item)
    return result


def collect_operations(runtime, limit=20, budget_bytes=None, failure_form="verbatim",
                       skip=()):
    """Summarize failed/uncertain operations under the current epochs.

    The summary never contains results or failure objects. An uncertain write
    advanced the data epoch itself, so it stays visible under the current
    epoch until the Host reconciles it; a plain failure is only published while
    the data epoch still matches the one it was observed in. ``budget_bytes``
    caps the published bytes; the first item that would overflow stops
    collection instead of silently overspending.
    """
    items, used = [], 0
    ordered = sorted(runtime.operations.items(),
                     key=lambda pair: (pair[1].get("created_at", 0), str(pair[0])))
    for key, record in ordered:
        state = record.get("state")
        if state not in {"failed", "uncertain"}:
            continue
        if key in skip:
            # A read the host tried on its own (reading ahead): the agent did
            # not attempt it, and it may name things this agent never asked about.
            continue
        if record.get("error_code") == "invalid_arguments":
            # A malformed request is not a fact about the tool or the data: an
            # agent shown it tends to give up on the tool altogether.
            continue
        if _scheduled(runtime):
            # Tag-versioned conditions replace the global epochs.
            if not runtime.operation_current(record):
                continue
        elif record.get("auth_epoch") != runtime.auth_epoch:
            continue
        elif state == "failed" and record.get("data_epoch") != runtime.data_epoch:
            continue
        request = record.get("request") or {}
        item = {"name": request.get("name"),
                "arguments": redact(copy.deepcopy(request.get("arguments"))),
                "state": state,
                "error_code": record.get("error_code"),
                "outcome": record.get("outcome"),
                "attempts": record.get("attempts"),
                "retry_at": record.get("retry_at")}
        if state == "uncertain":
            item["note"] = "reconcile before retry"
        if failure_form == "described":
            item = {"state": state, "description": describe_failure(record)}
        if budget_bytes is not None:
            size = _json_bytes(item)
            if used + size > budget_bytes:
                break
            used += size
        items.append(item)
        if len(items) >= limit:
            break
    return items


def reference_large_repeat(name, arguments, result, seen, min_bytes):
    """Hand a large result to the model once; later byte-identical copies
    become a short pointer to the call that first returned it.

    A cache hit costs no request, but its result would still be written into
    the context in full every time. ``seen`` maps a fingerprint to the first
    call that produced it. Results below ``min_bytes`` are returned unchanged
    and are not remembered: repeating a small value costs little, and keeping
    it next to the question is safer. Returns ``(payload, saved_bytes)``.
    """
    payload = {"name": name, "result": result}
    size = _json_bytes(payload)
    if not min_bytes or size < min_bytes:
        return payload, 0
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    if fingerprint not in seen:
        seen[fingerprint] = {"name": name, "arguments": arguments}
        return payload, 0
    reference = {"name": name, "result_ref": fingerprint[:16],
                 "same_result_as": seen[fingerprint],
                 "note": "byte-identical to the result that earlier call returned in "
                         "this conversation; it is current, read the values there"}
    return reference, max(0, size - _json_bytes(reference))


def dedupe_result(result, seen):
    """Replace a byte-identical repeat with a reference to the earlier result.

    Returns ``(payload, saved_bytes, duplicated)``. The fingerprint is added
    to ``seen`` on first use; ``saved_bytes`` is the serialized byte difference
    between the original payload and the reference, never negative.
    """
    canonical = json.dumps(result, sort_keys=True, separators=(",", ":"), default=str)
    fingerprint = hashlib.sha256(canonical.encode()).hexdigest()
    if fingerprint not in seen:
        seen.add(fingerprint)
        return result, 0, False
    reference = {"name": result.get("name"), "result_ref": fingerprint[:16],
                 "note": "identical to earlier result"}
    saved = max(0, _json_bytes(result) - _json_bytes(reference))
    return reference, saved, True
