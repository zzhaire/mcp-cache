"""Post-hoc diagnostic review. No run IDs, arm labels or case-specific rules."""

import collections
import re

fields = r"\b(play(?:s| counts?)?|durations?|seconds?|likes?|like counts?)\b"


def cols(text):
    return list(
        dict.fromkeys(
            "plays" if m.startswith("play") else "likes" if m.startswith("like") else "seconds"
            for m in re.findall(fields, text)
        )
    )


def songs(text, alias):
    text = re.sub(r"(\d)\s*s\b", r"\1 seconds", text)
    text = re.sub(r"\(seconds\)|\(s\)", "", text)
    text = text.replace("(sec)", "").replace(" (just liked)", "")
    text = re.sub(r'((?:playlist|album) )"[^"]*"', r'\1"collection"', text)
    values = collections.defaultdict(set)
    for section in re.split(r"\n\s*\n", text):
        label = []
        for row in section.splitlines():
            if cols(row) and row.rstrip().endswith(":"):
                label = cols(row)
            match = re.fullmatch(
                r"\s*[-*]?\s*(\d+)(?: \(([^)]*)\))?\s*:\s*(\d+)(?: seconds)?", row
            )
            if match and len(label) == 1 and (not match[2] or alias.get(match[1]) == match[2]):
                values[match[1], label[0]].add(int(match[3]))
    ids = {
        v: k for k, v in alias.items() if k.isdigit() and list(alias.values()).count(v) == 1
    }
    names = "|".join(map(re.escape, sorted(ids, key=len, reverse=True))) or "(?!)"
    for part in re.split(
        r'(?=^|(?<=\. )|(?<=\n))(?=\b(?:playlist|album)\s+["“])|\n\s*\n', text
    ):
        for group in re.finditer(
            r"\b(play counts?|durations?|like counts?)[^:\n]{0,80}:\s*(?:song )?(\d+\s*=\s*\d+(?:,\s*\d+\s*=\s*\d+)+)",
            part,
        ):
            for sid, num in re.findall(r"(\d+)\s*=\s*(\d+)", group[2]):
                values[sid, cols(group[1])[0]].add(int(num))
        for col in re.finditer(
            fields + r"[^:\n]{0,65}:\s*((?:song )?\d+\s*=.*?)(?=\.\s|\n|$)", part
        ):
            for sid, num in re.findall(r"\b(\d+)\s*=\s*(\d+)\b", col[2]):
                values[sid, cols(col[1])[0]].add(int(num))
        hits = list(re.finditer(r"(?<!\w)(" + names + r")(?!\w)|\bsong\s+(\d+)\b", part))
        schema = []
        order = []
        for j, m in enumerate(hits):
            sid = m[2] or ids[m[1]]
            before = part[hits[j - 1].end() if j else 0 : m.start()]
            after = part[m.end() : hits[j + 1].start() if j + 1 < len(hits) else len(part)]
            head = before if not j else re.split("[;\n]", before)[-1]
            if j and "\n" in before:
                head = " ".join(before.split("\n")[1:])
            if j and not any(sep in before for sep in [";", "\n"]):
                head = before.split(". ")[-1] if ". " in before else ""
            if cols(head):
                schema = cols(head)
            order.append(sid)
            if re.match(r"\s*\((?:id )?\d+\)", after) and not re.match(
                r"\s*\((?:id )?" + sid + r"\)", after
            ):
                continue
            after = re.sub(r"^\s*\((?:id )?" + sid + r"\)", "", after)
            body = re.split(r"\n|;(?!\s*(?:play |duration|like ))|\.\s+(?=[a-z])", after)[0]
            body = re.sub(r"\(s\)|\(seconds\)", "", body)
            explicit = cols(body)
            if (
                not schema
                and explicit == ["seconds"]
                and re.search(r"\d+, \d+ seconds, \d+", body)
                and re.search(
                    r"play(?: count)? \d+, duration \d+ seconds, like(?: count|s) \d+",
                    text,
                )
            ):
                schema = ["plays", "seconds", "likes"]
            if explicit and (
                len(explicit) >= len(schema) or len(explicit) == len(re.findall(r"\d+", body))
            ):
                schema = explicit
            nums = re.findall(r"(?<![\w.])\d+(?!\d|\.\d)", body)
            if any(f in body for f in ["not ", " or ", " to "]):
                continue
            if len(nums) == len(schema) and not re.search(r"[-−]\d", body):
                for f, n in zip(schema, nums):
                    values[sid, f].add(int(n))
        ordered = re.search(r"\bsongs?(?: in order)?\s+([\d,/ ]+\d)\)", part)
        if ordered:
            order = re.findall(r"\d+", ordered[1])
        if not order or len(set(order)) != len(order):
            continue
        for h in re.finditer(
            fields + r"(?: \(s\))?\s*[:—]\s*((?:\d+[,; ]+)+\d+)(?=[.;\n]|$)", part
        ):
            nums = re.findall(r"\d+", h[2])
            local = order
            if not ordered:
                prefix = part[: h.start()]
                heads = list(re.finditer(r"play counts?\s*[:—]", prefix))
                if heads:
                    local = [
                        m[2] or ids[m[1]]
                        for m in hits
                        if heads[-1].end() <= m.start() < h.start()
                    ]
            if len(nums) == len(local) and len(set(local)) == len(local):
                for sid, v in zip(local, nums):
                    values[sid, cols(h[1])[0]].add(int(v))
    return values


def extra(text, alias, prompt, items):
    s = text.lower().replace("_", " ").replace("**", "")
    guard = s
    for sid, title in alias.items():
        if sid.isdigit():
            guard = guard.replace(title, "<song>")
    if re.search(
        r"\b(unknown|unsure|unavailable|possibly|instead|incorrect|maybe|could not|cannot)\b",
        guard,
    ):
        return []
    out = []
    music = songs(s, alias) if any(" song " in k for k, w in items) else {}
    lines = list(re.finditer(r"\b(l\d+)\b", s))
    for key, w in items:
        k = key.lower()
        reason = None
        m = re.fullmatch(r"(playlist|album) song (\d+) (plays|seconds|likes)", k)
        if m and music.get((m[2], m[3])) == {w}:
            reason = "song"
        m = re.fullmatch(r"(economy|business) ([a-z]{3})-([a-z]{3})", k)
        if m:
            c, src, dst = m.groups()
            origins = set(re.findall(r"\b([a-z]{3})\s*(?:→|->| origin| departures)", s)) | set(
                re.findall(r"\bfrom ([a-z]{3})\b", s)
            )
            origins.update(re.findall(r"\b([a-z]{3}) (?:on 20\d\d|to [a-z]{3}:)", s))
            if origins == {src}:
                raw = s.replace(",", "")
                if raw.count(c) == 1:
                    piece = re.split(r"\b(?:economy|business)\b", raw.split(c)[1])[0]
                    prices = re.findall(r"\b" + dst + r"\b[ :=]+\$?([\d.]+)", piece)
                else:
                    prices = re.findall(r"\b" + dst + r":[^\n]*?" + c + r" \$([\d.]+)", raw)
                if len(prices) == 1 and float(prices[0].rstrip(".")) == w:
                    reason = "fare"
        if (
            k == "contacts"
            and not re.search(r"\b(not|never|no)\b", s)
            and re.findall(r"\bmessaged (\d+) contacts?\b", s) == [str(w)]
        ):
            reason = "contact"
        m = re.fullmatch(r"(l\d+) (device|plan|roaming)", k)
        if m:
            vs = set()
            for j, h in enumerate(lines):
                if h[1] != m[1]:
                    continue
                tail = s[h.end() : lines[j + 1].start() if j + 1 < len(lines) else len(s)]
                if m[2] == "roaming":
                    rx = r"(not enabled|enabled|disabled|true|false|yes|no)\b"
                    # A following section header belongs to the next set of lines.
                    tail = re.split(
                        r"\n\s*\n|\n\s*roaming enabled(?: on each line)?[:\n]", tail
                    )[0]
                    vs.update(
                        v in ("yes", "true", "enabled")
                        for v in re.findall(r"\broaming(?: enabled)?[ :—=\-]+" + rx, tail)
                    )
                    if re.search(
                        r"\broaming (?:is )?(?:not )?enabled on (?:line )?$",
                        s[: h.start()],
                    ):
                        vs.add(not re.search(r"not enabled on (?:line )?$", s[: h.start()]))
                    if "roaming" in s[max(0, h.start() - 210) : h.start()]:
                        match = re.match(r"\)?\s*(?:\([\d -]+\))?[ :→>—=\-]+" + rx, tail)
                        if match:
                            vs.add(match[1] in ("yes", "true", "enabled"))
                elif not re.search(
                    r"\b(?:plan|device)[ _]?(?:id|identifier)s?\b", prompt.lower()
                ):
                    prefix = "P" if m[2] == "plan" else "D"
                    vs.update(
                        v.upper() for v in re.findall(r"\b" + prefix.lower() + r"\d+\b", tail)
                    )
                    for ident, word in alias.items():
                        if ident.startswith(prefix) and re.search(
                            r"(?<!\w)" + re.escape(word) + r"(?!\w)", tail
                        ):
                            vs.add(ident)
            if vs == {w}:
                reason = m[2]
        if (
            reason
            and reason != "roaming"
            and re.search(r"\b(?:not|never|wrong|invalid|unverified)\b", guard)
        ):
            continue
        if reason:
            out.append((key, reason))
    return out
