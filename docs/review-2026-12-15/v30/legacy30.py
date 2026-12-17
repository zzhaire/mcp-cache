"""Original Merchant time classifier, for the alignment-only ablation."""

import re

VOLATILE = re.compile(
    r"\b(right now|now|current(ly)?|latest|live|real[- ]?time|at the moment|at present|"
    r"as of now|up[- ]to[- ]date|still)\b",
    re.I,
)
RELATIVE = re.compile(
    r"\b(today|yesterday|tomorrow|this (week|month|year)|last (week|month|year|\d+ days?)|"
    r"past (week|month|year|\d+ days?)|(\d+|a|one|two|three) (days?|weeks?|months?) ago|"
    r"recent(ly)?)\b",
    re.I,
)
MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|"
    "november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)
ANCHORED = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|("
    + MONTHS
    + r")\.? \d{1,2}(st|nd|rd|th)?"
    r"(,? \d{4})?|\d{1,2}(st|nd|rd|th)? (of )?("
    + MONTHS
    + r")(,? \d{4})?|(in|during) \d{4})\b",
    re.I,
)


def classify(text):
    if VOLATILE.search(text or ""):
        return "volatile"
    if RELATIVE.search(text or ""):
        return "relative"
    if ANCHORED.search(text or ""):
        return "anchored"
    return "static"
