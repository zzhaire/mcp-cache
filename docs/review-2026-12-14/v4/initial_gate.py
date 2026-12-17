"""Client-side read policy. No lab timeline, notifications, or oracle inputs."""

import re
from ours.publication import _named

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
_ORDERED = re.compile(
    r"\b(?:then|after|before|first|next|finally|in order|twice|"
    r"transfer|move|order|purchase|send|pay|sign|log|delete|change)\b",
    re.I,
)


def eligible_history(history, question, mode, access, speaker, task, step, tools):
    """A preview is a paid read, usable only in the current decision.

    Only target requests already made by this speaker in this task. An explicit
    freshness request must identify a single read with literal arguments.
    """
    if mode == "explicit" and (
        step or not _FRESH.search(question) or _ORDERED.search(question)
    ):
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
            or (spec.get("principal") and not record["subject"])
        ):
            continue
        if mode == "explicit" and not _named(record["arguments"], question):
            continue
        candidates[key] = record
    return {} if mode == "explicit" and len(candidates) != 1 else candidates
