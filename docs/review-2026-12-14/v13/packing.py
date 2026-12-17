"""Lossless shadow representation. Keep the actual model interface untouched."""

import json
from functools import lru_cache
import tiktoken
from ours.publication import publishable, REPLACEMENTS_PREFACE
from consume import key

enc = tiktoken.get_encoding("o200k_base")


def tokens(s):
    return len(enc.encode_ordinary(s))


def group(rows):
    if len(rows) < 2 or not all(
        isinstance(x, dict) and x.keys() == rows[0].keys() for x in rows
    ):
        return None
    common = {
        k: v for k, v in rows[0].items() if all(key(x[k]) == key(v) for x in rows[1:])
    }
    cols = [k for k in rows[0] if k not in common]
    if not cols:
        return None
    return {
        "common": common,
        "columns": cols,
        "rows": [[r[k] for k in cols] for r in rows],
    }


def restore(g):
    return [
        dict(g["common"], **dict(zip(g["columns"], r, strict=True))) for r in g["rows"]
    ]


def compact(rows):
    if not rows or any(
        set(x) != {"result", "name"}
        or not isinstance(x["result"], dict)
        or "error" in x["result"]
        or not publishable(x)
        for x in rows
    ):
        return
    if len({x["name"] for x in rows}) != 1:
        return
    packed = group([x["result"] for x in rows])
    if packed is None:
        return
    name = rows[0]["name"]
    assert key([dict(name=name, result=r) for r in restore(packed)]) == key(rows)
    return dict(role="tool", content={"name": name, "results_in_call_order": packed})


def pack(msgs):
    out = []
    i = 0
    count = 0
    while i < len(msgs):
        m = msgs[i]
        if m["role"] == "tool" and set(m) == {"role", "content"}:
            name = json.loads(m["content"])["name"]
            j = i + 1
            while (
                j < len(msgs)
                and msgs[j]["role"] == "tool"
                and set(msgs[j]) == {"role", "content"}
                and json.loads(msgs[j]["content"]).get("name") == name
            ):
                j += 1
            rows = msgs[i:j]
            alt = (
                compact([json.loads(x["content"]) for x in rows])
                if len(rows) > 1
                else None
            )
            if alt and tokens(key([alt])) < tokens(key(rows)):
                out.append(alt)
                count += 1
            else:
                out.extend(rows)
            i = j
            continue
        if m["role"] == "runtime" and REPLACEMENTS_PREFACE in m["content"]:
            start, tail = m["content"].split(REPLACEMENTS_PREFACE, 1)
            reads, end = json.JSONDecoder().raw_decode(tail)
            if reads and all(
                set(r) == {"call", "arguments", "values"} and publishable(r)
                for r in reads
            ):
                packed = group(reads)
                if packed:
                    assert key(restore(packed)) == key(reads)
                    alt = dict(
                        m,
                        content=start + REPLACEMENTS_PREFACE + key(packed) + tail[end:],
                    )
                    if tokens(key(alt)) < tokens(key(m)):
                        m = alt
                        count += 1
        out.append(m)
        i += 1
    return out, count


def meter(context, msgs, s):
    preamble, raw = context.split("Conversation:\n", 1)
    assert raw == json.dumps(msgs)
    packed, count = pack(msgs)

    def tooltext(ms):
        return json.dumps([m for m in ms if m["role"] in ("tool", "runtime")])

    before, after = tokens(context), tokens(
        preamble + "Conversation:\n" + json.dumps(packed)
    )
    s["tokens"] += before
    s["packed_tokens"] += min(before, after)
    s["tools_tokens"] += tokens(tooltext(msgs))
    s["packed_tools_tokens"] += tokens(tooltext(packed if after < before else msgs))
    s["pack_groups"] += count if after < before else 0
    s["frames"] += 1
    s["changed_frames"] += int(after < before)
