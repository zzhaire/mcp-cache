"""Supplementary review rules for equivalent values."""

import collections
import re


def extra(text, prompt, items):
    s = text.lower().replace("**", "").replace("_", " ")
    # Separate a trailing tool execution status only when it contains no values,
    # currency names, fare fields, or statement that the data itself was uncertain.
    note = re.search(r"\s+\((?:note|tool status): ([^()]+)\)\s*$", s)
    if (
        note
        and "tool" in note[1]
        and re.search(r"\b(?:call|login|authentication)\b", note[1])
        and not re.search(
            r"\d|[$€£¥₹]|\b(?:not|incorrect|unverified|uncertain|value|price|fare|rate|amount|data|currency|wrong|estimated|stale|unreliable|invalid)\b",
            note[1],
        )
    ):
        s = s[: note.start()]
    # Explicit line-state tables can use a local negation.
    local = {}
    if not re.search(
        r"\b(?:unknown|uncertain|maybe|unsure|instead|incorrect|cannot|unable|possibly|unconfirmed|unavailable|unverified)\b",
        s,
    ):
        flags = collections.defaultdict(set)
        for segment in re.findall(r"\broaming(?: is)? enabled\s*:?\s*([^.\n]+)", s):
            for m in re.finditer(
                r"\b(l\d+)\s*(?:→|->|:|=|\()\s*(yes|no|true|false)\b", segment
            ):
                flags[m[1]].add(m[2] in ("yes", "true"))
        for key, w in items:
            m = re.fullmatch(r"(l\d+) roaming", key.lower())
            if m and flags[m[1]] == {w} and len(re.findall(r"\broaming\b", s)) == 1:
                local[key] = "explicit_roaming"
    if re.search(
        r"\b(?:not|unknown|unsure|incorrect|maybe|cannot|unable|possibly|unavailable|never|instead|approximate|about|roughly)\b",
        s,
    ):
        return local
    out = local
    from .explicit import explicit

    music = explicit(s)
    field = {
        "play count": "plays",
        "play counts": "plays",
        "plays": "plays",
        "durations": "seconds",
        "duration": "seconds",
        "like counts": "likes",
        "likes": "likes",
        "like count": "likes",
    }
    for part in re.finditer(
        r"\b(play counts?|plays|durations?|like counts?|likes)(?: \((?:s|seconds)\))?\s*[:—]\s*(\[\d+\]\s*=\s*\d+(?:,\s*\[\d+\]\s*=\s*\d+)*)",
        s,
    ):
        for sid, v in re.findall(r"\[(\d+)\]\s*=\s*(\d+)", part[2]):
            music[sid, field[part[1]]].add(int(v))
    if re.search(r"\(play count, duration s, like count\)", s) and not re.search(
        r"\((?:duration|like count|plays),", s
    ):
        for m in re.finditer(
            r"\((\d+)\)\s+(\d+),\s*(\d+),\s*(\d+)(?=;|\.|\s*$)", s, re.MULTILINE
        ):
            for k, v in zip(("plays", "seconds", "likes"), m.groups()[1:]):
                music[m[1], k].add(int(v))
    for key, w in items:
        k = key.lower()
        m = re.fullmatch(r"(?:playlist|album) song (\d+) (plays|seconds|likes)", k)
        if m and music[m.groups()] == {w}:
            out[key] = "explicit_song_id"
        m = re.fullmatch(r"(economy|business) ([a-z]{3})-([a-z]{3})", k)
        if m:
            c, src, dst = m.groups()
            origins = set(re.findall(r"\b([a-z]{3})\s*(?:→|->| to (?:each|[a-z]{3})\b)", s))
            origins.update(re.findall(r"\bfrom ([a-z]{3})\b", s))
            origins.update(re.findall(r"\b([a-z]{3}) (?:on 20\d\d|departures|origin)\b", s))
            requested = set(re.findall(r"\bfrom ([a-z]{3})\b", prompt.lower()))
            if (
                (origins and origins != {src})
                or (requested and requested != {src})
                or not (origins or requested)
            ):
                continue
            dates = set(re.findall(r"20\d\d-\d\d-\d\d", prompt))
            given = set(re.findall(r"20\d\d-\d\d-\d\d", s))
            if len(dates) > 1 or given and dates and given != dates:
                continue
            if len(re.findall(r"\b" + c + r"\b", s)) != 1:
                continue
            section = re.split(r"\b(?:economy|business)\b", s.split(c, 1)[1])[0]
            hits = re.findall(
                r"\b"
                + dst
                + r"\b\s*[:=]?\s*\$((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?!\d|[.,]\d)",
                section,
            )
            if (
                len(hits) == 1
                and float(hits[0].replace(",", "")) == w
                and len(re.findall(r"\b" + dst + r"\b", section)) == 1
            ):
                out[key] = "fare_by_destination"
        m = re.fullmatch(r"100 usd in ([a-z]{3})", k)
        if m:
            label = m[1]
            symbols = {"eur": "€", "gbp": "£", "jpy": "¥", "inr": "₹", "cad": "c\\$"}
            sections = re.findall(r"\b100 usd converts to:\s*([^\n]+)", s)
            if len(sections) == 1 and label in symbols:
                matches = re.findall(
                    r"\b"
                    + label
                    + r"\s+(?:"
                    + symbols[label]
                    + r")?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?!\d|[.,]\d)",
                    sections[0],
                )
                if (
                    len(matches) == 1
                    and s.count(label) == 1
                    and float(matches[0].replace(",", "")) == w
                ):
                    out[key] = "explicit_fx"
        if k == "used":
            hits = re.findall(
                r"\bdata usage on line (l\d+) this billing cycle:\s*(\d+(?:\.\d+)?) gb\b",
                s,
            )
            hits += re.findall(
                r"\b(l\d+) data usage this (?:billing )?cycle:\s*(\d+(?:\.\d+)?) gb\b",
                s,
            )
            if len(hits) == 1 and hits[0][0] in prompt.lower() and float(hits[0][1]) == w:
                out[key] = "usage_explicit"
    return out
