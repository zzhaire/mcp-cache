"""Lossless, per-decision serialization of already delivered, scoped observations."""

import json
from ours.publication import REPLACEMENTS_PREFACE as PREFACE, publishable
from packing import tokens
from consume import key

GUIDE = (
    "Tools in order: [name,result] or the zero-based index of an identical earlier pair in this input. "
    "Published reads: [name,arguments,values]. References describe the marked observation only, never authorization to reuse it.\n"
)


def eligible(message, reads):
    if set(message) != {"role", "content"} or message["role"] != "tool":
        return
    p = json.loads(message["content"])
    if set(p) != {"name", "result"} or p["name"] not in reads or not publishable(p):
        return
    if isinstance(p["result"], dict) and "error" in p["result"]:
        return
    if json.dumps(p) != message["content"]:
        return
    return [p["name"], p["result"]]


def encode(msgs, reads):
    out = []
    known = {}
    count = refs = pub = 0
    for m in msgs:
        pair = eligible(m, reads)
        if pair is not None:
            k = json.dumps(pair, allow_nan=False)
            if k in known:
                pair = known[k]
                refs += 1
            else:
                known[k] = count
            count += 1
            if not out or set(out[-1]) != {"tools"}:
                out.append({"tools": []})
            out[-1]["tools"].append(pair)
            continue
        if (
            set(m) == {"role", "content"}
            and m["role"] == "runtime"
            and PREFACE in m["content"]
        ):
            prefix, tail = m["content"].split(PREFACE, 1)
            items, end = json.JSONDecoder().raw_decode(tail)
            if items and all(
                list(x) == ["call", "arguments", "values"] and publishable(x)
                for x in items
            ):
                pub += len(items)
                m = dict(
                    runtime=[
                        prefix + PREFACE,
                        [[x["call"], x["arguments"], x["values"]] for x in items],
                        tail[end:],
                    ]
                )
        out.append(m)
    return out, refs, pub


def decode(out):
    seen = []
    msgs = []
    for obj in out:
        if set(obj) == {"tools"}:
            for pair in obj["tools"]:
                if type(pair) is int:
                    if not 0 <= pair < len(seen):
                        raise ValueError("invalid index")
                    pair = seen[pair]
                seen.append(pair)
                msgs.append(
                    dict(
                        role="tool",
                        content=json.dumps(dict(name=pair[0], result=pair[1])),
                    )
                )
        elif set(obj) == {"runtime"}:
            prefix, rows, end = obj["runtime"]
            records = [dict(call=n, arguments=a, values=v) for n, a, v in rows]
            msgs.append(
                dict(
                    role="runtime",
                    content=prefix + json.dumps(records, separators=(",", ":")) + end,
                )
            )
        else:
            msgs.append(obj)
    return msgs


def roundtrip(context, msgs, reads, stats):
    header = context.split("Conversation:\n", 1)[0] + "Conversation:\n"
    packed, refs, pub = encode(msgs, reads)

    # Keep ordinary messages (including the user's words) intact. Avoid counting
    # whitespace savings on unrelated messages as a benefit of this method.
    def stream(ms):
        return (
            "["
            + ", ".join(
                json.dumps(m) if "role" in m else json.dumps(m, separators=(",", ":"))
                for m in ms
            )
            + "]"
        )

    def cost(ms):
        return tokens(
            stream([m for m in ms if m.get("role", "tool") in ("tool", "runtime")])
        )

    body = stream(packed)
    restored = header + json.dumps(decode(json.loads(body)))
    assert restored == context
    original = tokens(context)
    alt = tokens(header + GUIDE + body)
    stats["frames"] += 1
    stats["tokens"] += original
    stats["tools_tokens"] += cost(msgs)
    stats["packed_tokens"] += min(original, alt)
    if alt < original:
        stats["changed_frames"] += 1
        stats["packed_tools_tokens"] += cost(packed) + tokens(GUIDE)
        stats["refs"] += refs
        stats["display_rows"] += pub
    else:
        stats["packed_tools_tokens"] += cost(msgs)
    return restored
