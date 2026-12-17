"""Second pass: short directions triggered by the decision state, never by the case."""

import json
import re
from planning import SEP, PAGE, ledger

NAMED = re.compile(r"\b(?:checking|savings)\b", re.I)
WHOLE = re.compile(r"\b(?:every|all|which|list|owned|belong\w*)\b", re.I)
REPEAT = re.compile(r"\b(?:again|repeat|recheck|confirm|once more|refresh)\b", re.I)
ORDER = re.compile(
    r"\b(?:after|before|then|order|twice|each time|first|second|times|separately)\b",
    re.I,
)


def focused(context):
    pre, sep, raw = context.partition(SEP)
    if not sep:
        return context
    msgs = json.loads(raw)
    idx = next(
        (i for i in range(len(msgs) - 1, -1, -1) if msgs[i].get("role") == "user"), None
    )
    if idx is None:
        return context
    q = msgs[idx]["content"]
    if not isinstance(q, str) or not q.isascii():
        return context
    tail = msgs[idx + 1 :]
    hints = []
    if "bank_get_balance" in pre and NAMED.search(q) and not WHOLE.search(q):
        hints.append(
            "Use explicitly named accounts directly. List only for discovery, ambiguity or a rejected identifier."
        )
    if (
        "spotify__show_playlist_library" in pre
        and "page_limit" in pre
        and "playlist" in q.lower()
    ):
        hints.append(PAGE)
    if REPEAT.search(q) and ORDER.search(q):
        hints.append(
            "Perform all observations in the requested order and identify first and subsequent values explicitly."
        )
    elif REPEAT.search(q) and ledger(tail):
        hints.append(
            "Tool replies AFTER this user message count toward this repeat. Check each requested field. If all observations succeeded and no later change or further action is requested, answer now with calls=[]; otherwise complete the missing work. Earlier turns cannot confirm current values."
        )
    if not hints:
        return context
    return pre + "\n" + " ".join(hints) + sep + raw
