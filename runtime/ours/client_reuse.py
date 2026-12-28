"""Local read preview selection. No server events, shared memory or audit inputs."""

import re

from ours.publication import _named, publishable

LIVE_HINT = (
    "Earlier turns are historical. For a current or repeated observation, read again "
    "unless this decision already includes the requested fresh result. Respect the "
    "order of any requested checks, even within one turn. Never repeat a write to refresh data. "
)
_FRESH = re.compile(
    r"\b(?:now|currently|current|latest|again|re-?check|re-?confirm|"
    r"confirm|refresh|once more|up to date)\b",
    re.I,
)
_EXCLUDE = re.compile(
    r"\b(?:no|not|never|without|avoid|skip|stop|only if|unless|if|except|"
    r"previous|historical|earlier|last|old|past|was|were|yesterday|"
    r"then|after|before|first|next|finally|in order|twice|and|or|also|"
    r"transfer|move|order|purchase|send|pay|sign|log|delete|change|update|"
    r"switch|password|credentials?|user|token)\b|n['’]t\b|[;:\n]",
    re.I,
)
_READ_REQUEST = re.compile(
    r"^(?:please\s+)?(?:what(?: is| are|'s)|show(?: me)?|tell me|give me|"
    r"get|read|check|re-?check|re-?confirm|confirm|refresh)\s+",
    re.I,
)
_GENERIC = {
    "get",
    "read",
    "list",
    "show",
    "find",
    "fetch",
    "by",
    "id",
    "details",
    "data",
}


def _specific(name, arguments, request):
    # The same named account may belong to several different reads. Require
    # the object of the tool as well as *all* its arguments in the request.
    words = re.findall(r"[a-z]+", name.lower())
    if not words or words[-1] in _GENERIC or len(words[-1]) < 3:
        return False
    return (
        _named(arguments, request)
        and re.search(rf"\b{re.escape(words[-1])}\b", request, re.I) is not None
    )


def eligible_history(history, question, mode, access, speaker, task, step, tools):
    """Offer at most one live, paid read to this decision.

    This narrow English grammar is an optimization, never an authorization
    check. Other languages and ambiguous requests follow normal tool dispatch.
    """
    if (
        mode != "precise"
        or step
        or not question.isascii()
        or _EXCLUDE.search(question)
        or question.count("?") > 1
    ):
        return {}
    request = question.strip().rstrip("?.!").split(". ")[-1]
    if not _FRESH.search(request) or not _READ_REQUEST.match(request):
        return {}
    names = {tool["name"] for tool in tools}
    candidates = {}
    for key, record in history.items():
        name = record["name"]
        spec = access.lab_contract.get(name, {})
        if (
            not record.get("safe_preview")
            or record.get("speaker") != speaker
            or record.get("task") != task
            or name not in names
            or record["subject"] != access.subject_of(name)
            or spec.get("kind") != "read"
            or spec.get("fresh_class") not in ("static", "slow")
            or "principal" not in spec
            or (spec["principal"] and not record["subject"])
            or not publishable(record["arguments"])
            or not _specific(name, record["arguments"], request)
        ):
            continue
        candidates[key] = record
    return candidates if len(candidates) == 1 else {}
