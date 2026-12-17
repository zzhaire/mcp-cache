"""English lab decision hints. No access to tasks, events, traces or tool dispatch."""

import json
import re

SEP = "\nConversation:\n"
DIRECT = (
    "For named accounts (e.g. checking or savings) use the supplied account name "
    "directly with bank_get_balance. Do not list accounts as a precaution. "
    "Discover identifiers if unknown, ambiguous or rejected, or to establish "
    "membership when asked for all accounts. Similarly use explicit SKUs directly. "
    "Fetch only requested fields. Keep all required actions and post-write reads. "
)
FRESH = (
    "Plan one observation per requested entity and point in time. "
    "Use the latest applicable runtime facts and successful results this turn. "
    "For a new current or repeated request, obtain every dynamic field afresh. "
    "Only use earlier numbers for explicit retrospective calculations. "
    "Group independent missing reads with known arguments; preserve sequence, "
    "including repeated observations, and label each in order in the answer. "
)
SESSION = (
    "Honor explicit sign-ins. Otherwise try the requested operation in the existing "
    "session without a login or probe. On an auth failure recover only that app "
    "and retry only unfulfilled work. Never repeat a successful write. "
)
PAGE = (
    "For playlist library search use page_index 0 and page_limit 20 if supported, "
    "then advance page_index with that same limit until found or exhausted. "
    "Use returned fields directly if sufficient; retrieve missing details only. "
    "Do not guess IDs or skip required verification. "
)
# Fixed vocabulary only; never echo response fields, identifiers or token values.
READS = {
    "bank_get_balance",
    "bank_list_accounts",
    "shop_list_items",
    "shop_get_item",
    "shop_list_orders",
    "shop_get_price",
    "shop_get_stock",
    "ref_get_rate",
    "ref_list_currencies",
}


def ledger(messages):
    labels = []
    for item in messages:
        if item.get("role") != "tool":
            continue
        try:
            data = json.loads(item["content"])
        except (ValueError, TypeError, KeyError):
            labels.clear()
            continue
        if (
            not isinstance(data, dict)
            or data.get("name") not in READS
            or "result" not in data
        ):
            labels.clear()
            continue
        value = data["result"]
        if (
            not isinstance(value, (dict, list))
            or isinstance(value, dict)
            and ("error" in value or "exception" in value)
        ):
            labels.clear()
            continue
        labels.append(data["name"])
    return (
        "Recent read replies this turn in order (check arguments and success): "
        + ", ".join(labels[-12:])
        + ". "
        if labels
        else ""
    )


def prepare(context, arm):
    pre, sep, raw = context.partition(SEP)
    if not sep:
        return context
    msgs = json.loads(raw)
    index = next(
        (i for i in range(len(msgs) - 1, -1, -1) if msgs[i].get("role") == "user"), None
    )
    if index is None:
        return context
    question = msgs[index]["content"]
    if not isinstance(question, str) or not question.isascii():
        return context
    hints = []
    if (
        arm in ("plan", "direct")
        and "bank_get_balance" in pre
        and re.search(r"\b(?:balances?|checking|savings|sku-\w+)\b", question, re.I)
    ):
        hints.append(DIRECT)
    if arm in ("plan", "ledger"):
        hints.append(FRESH + ledger(msgs[index + 1 :]))
    if (
        arm in ("plan", "session")
        and "auth_login" in pre
        and re.search(r"\b(?:sign|login|log|session|orders?)\b", question, re.I)
    ):
        hints.append(SESSION)
    if (
        arm in ("plan", "page")
        and "spotify__show_playlist_library" in pre
        and "page_limit" in pre
        and "playlist" in question.lower()
    ):
        hints.append(PAGE)
    if not hints:
        return context
    return pre + "\nPlanning guidance. " + "".join(hints) + sep + raw
