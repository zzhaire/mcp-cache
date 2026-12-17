"""Separate lab extension for a standalone Q&A cache embedded in a stateful agent."""

import re
from related_work.merchant.answer_cache import classify as temporal

# Do not answer a command or a context-dependent follow-up by copying text.
# Deliberately independent of scripts, expected calls, task ids, and outcomes.
COMMAND = re.compile(
    r"\b(?:sign|log)[ -]?(?:in|out)\b|\b(?:authenticate|logout|login|"
    r"buy|purchase|cancel|refund|submit|send|pay|withdraw|deposit|"
    r"transfer|move|create|delete|update|modify|change|remove|add|"
    r"play|pause|book|reserve|place an order|order \d+)\b",
    re.I,
)
FOLLOWUP = re.compile(
    r"\b(?:again|repeat|re-?check|once more|as before|same|those|these|"
    r"that (?:one|too|again)|all of (?:that|it)|do it|previous|above|"
    r"double[- ]check|refresh|another|instead|last round)\b",
    re.I,
)


def classify(text):
    if COMMAND.search(text or ""):
        return "command"
    if FOLLOWUP.search(text or ""):
        return "followup"
    return temporal(text)


def guarded(text):
    kind = classify(text)
    return "volatile" if kind in ("command", "followup") else kind
