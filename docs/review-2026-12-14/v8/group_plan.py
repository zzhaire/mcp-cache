"""Point to current, confirmed account coverage without copying balances or IDs."""

import json
import re
from planning import SEP, READS

ALL = re.compile(r"\b(?:every|all|each)\s+(?:bank\s+)?accounts?\b", re.I)


def prepare_group(context):
    pre, sep, raw = context.partition(SEP)
    if not sep or not all(t in pre for t in ("bank_get_balance", "bank_list_accounts")):
        return context
    msgs = json.loads(raw)
    start = next(
        (i for i in range(len(msgs) - 1, -1, -1) if msgs[i].get("role") == "user"), None
    )
    if start is None:
        return context
    question = msgs[start]["content"]
    if (
        not isinstance(question, str)
        or not question.isascii()
        or not ALL.search(question)
        or not re.search(r"\bbalances?\b", question, re.I)
    ):
        return context
    observed = set()
    for m in msgs[start + 1 :]:
        if m.get("role") != "tool":
            continue
        try:
            t = json.loads(m["content"])
        except (ValueError, KeyError, TypeError):
            return context
        if not isinstance(t, dict) or t.get("name") not in READS:
            observed.clear()
            continue
        v = t.get("result")
        if not isinstance(v, (list, dict)) or isinstance(v, dict) and "error" in v:
            observed.clear()
            continue
        if (
            t.get("name") == "bank_get_balance"
            and isinstance(v, dict)
            and type(v.get("balance")) is int
            and type(v.get("account")) is str
        ):
            observed.add(v["account"])
    note = (
        "For a full balance report establish current account membership and ownership. "
        "Use fresh observations for each requested account this turn. "
        f"Distinct balance replies in the recent read sequence this turn: {len(observed)}. "
        "Compare account names, not just counts. Group missing reads; switch to other "
        "requested fields when covered. Repeat only for another requested observation, "
        "a change, failure or uncertainty. Preserve requested order and all actions."
    )
    return pre + "\n" + note + sep + raw
