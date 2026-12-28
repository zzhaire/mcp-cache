"""Opt-in client hints. They neither authorize a call nor bypass dispatch."""

import re

PROFILE = "supervisor__show_profile"
# Synthetic AppWorld supervisor, fixed for one environment, no login or token.
_PROFILE_FIELDS = {
    "first_name",
    "last_name",
    "email",
    "phone_number",
    "birthday",
    "sex",
}


def profile_scope(base, task, speaker):
    return ["private-profile", base, task, speaker]


def private_profile(name, arguments, scope, meta):
    return (
        name == PROFILE
        and arguments == {}
        and isinstance(scope, list)
        and len(scope) == 4
        and scope[0] == "private-profile"
        and bool(scope[1])
        and meta.get("server") == "lab"
        and meta.get("app") == "supervisor"
        and meta.get("tool") == PROFILE
        and meta.get("principal", False) is None
        and meta.get("fresh_class") == "static"
        and meta.get("reads") == ["supervisor/state"]
    )


def profile_shape(value):
    return (
        isinstance(value, dict)
        and bool(value)
        and value.keys() <= _PROFILE_FIELDS
        and all(isinstance(v, str) for v in value.values())
    )


def disclose_public(question, history, tools):
    """Match a request for the whole public collection to individual rate keys."""
    if not re.search(
        r"\b(?:all|every|each)\s+(?:listed\s+)?currenc(?:y|ies)\b", question, re.I
    ):
        return history
    if not re.search(r"\b(?:exchange\s+)?rates?\b", question, re.I):
        return history
    names = {t["name"] for t in tools}
    if not {"ref_get_rate", "ref_list_currencies"} <= names:
        return history
    # Append candidate relevance only. Existing scope, TTL, eligibility,
    # version, byte budget and disclosure checks run on all matches.
    from ours.publication import clauses

    return {
        key: (
            {**record, "asked_with": clauses(question)}
            if record["name"] in ("ref_get_rate", "ref_list_currencies")
            else record
        )
        for key, record in history.items()
    }


def decision_note(step, reads):
    """Counts only. Do not copy historical values, tool arguments or credentials."""
    if not step:
        return (
            "A new user turn has begun. For repeated checks or current facts, "
            "obtain fresh observations even if the request says 'once more'. "
            "Use the current runtime block for any reads it covers. "
            "Group independent missing reads. Do not quote session identifiers. "
        )
    if not reads:
        return ""
    return (
        "Since the latest user message, the last batch returned "
        + str(reads)
        + " successful read result(s). Use them for the observations "
        "just requested. Fetch missing observations, and read again after relevant "
        "changes or whenever another observation was requested. Preserve the "
        "requested order. Do not quote session identifiers. "
    )
