"""Recover item scores from the oracle and unambiguous aliases in the action trace."""

import collections
import json
import re


def catalog(p):
    titles = collections.defaultdict(set)
    reverse = collections.defaultdict(set)
    for line in p.with_name(p.name.replace(".result.json", ".jsonl")).open():
        q = json.loads(line)
        if q["kind"] != "action" or q.get("name") != "spotify__show_song":
            continue
        r = q.get("result")
        if (
            not isinstance(r, dict)
            or not r.get("title")
            or r.get("song_id") != q["arguments"].get("song_id")
        ):
            continue
        title = r["title"].lower()
        sid = str(r["song_id"])
        titles[title].add(sid)
        reverse[sid].add(title)
    return {
        t: next(iter(ids))
        for t, ids in titles.items()
        if len(ids) == 1 and len(reverse[next(iter(ids))]) == 1
    }


def extract(text, titles):
    t = text.lower().replace("_", " ").replace("**", "")
    d = collections.defaultdict(list)

    def add(key, val):
        d[key].append(float(val.replace(",", "")))

    if re.search(
        r"\b(?:not|instead|incorrect|wrong|unknown|unavailable|maybe|possibly)\b",
        t.replace("not esim capable", ""),
    ):
        return d
    for m in re.finditer(
        r"\bsong\s+(\d+)\b[^;\n]{0,65}?(?:play count[ :=]+|played\s+)(\d+)\b", t
    ):
        add(("single", m[1], "plays"), m[2])
    num = r"((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    headers = list(re.finditer(r"\b(economy|business)\b|\b(?:100\s*usd|usd\s*100)\b", t))
    for i, h in enumerate(headers):
        body = t[h.end() : headers[i + 1].start() if i + 1 < len(headers) else None]
        if h[1]:
            origins = set(
                re.findall(r"(?:\bfrom\s+|\bfares?\s+\(?|\()([a-z]{3})\b(?![a-z])", body)
            )
            origins.discard("usd")
            origins.update(re.findall(r"\b([a-z]{3})->[a-z]{3}\b", body))
            if len(origins) > 1:
                continue
            origin = (
                next(iter(origins))
                if origins
                else (re.search(r"\b([a-z]{3})\s*\)?\s*:", body) or [None, None])[1]
            )
            if not origin:
                continue
            for m in re.finditer(r"\b([a-z]{3})\b[ :=\t$]+" + num + r"(?!\d|[.,-]\d)", body):
                if m[1] not in ("usd", "the", "for", "are", "and"):
                    add(("fare", h[1], origin, m[1]), m[2])
        else:
            for m in re.finditer(r"\b([a-z]{3})\b[ :=\t]+(?:[€£¥₹]|c\$)?" + num + r"\b", body):
                add(("fx", m[1]), m[2])
            for m in re.finditer(r"(?<![\d.])" + num + r"\s+([a-z]{3})\b", body):
                add(("fx", m[2]), m[1])
    lines = list(re.finditer(r"\b(l\d+)\b", t))
    for j, m in enumerate(lines):
        part = t[m.end() : lines[j + 1].start() if j + 1 < len(lines) else None]
        for v in re.finditer(
            r"\broaming(?:\s+enabled)?[ :|=\t-]+(yes|no|true|false|on|off|enabled(?!\s*(?::|per\b|by\b|on\b))|disabled)\b",
            part,
        ):
            d[("line", m[1], "roaming")].append(v[1] in ("yes", "true", "enabled", "on"))
    # A roaming heading may span several rows. Locate the answer by the line identifier.
    for j, m in enumerate(lines):
        prev = t[max(0, m.start() - 260) : m.start()]
        if "roaming" not in prev:
            continue
        rest = t[m.end() : lines[j + 1].start() if j + 1 < len(lines) else None]
        x = re.match(
            r"\)?\s*(?:\([\d -]+\))?[ :=\t-]+(?:roaming (?:now )?)?(yes|no|enabled(?!\s*[=:])|disabled|true|false)\b",
            rest,
        )
        if not x:
            continue
        k = ("line", m[1], "roaming")
        actual = x[1] in ("yes", "true", "enabled")
        if actual not in d[k]:
            d[k].append(actual)
    if "roaming" in t:
        for row in re.split(r"\n(?=(?:[-*] )?line l\d+)", t):
            line = re.match(r"^(?:[-*] )?line (l\d+)\b", row)
            values = re.findall(r"(?m)^- roaming enabled: (yes|no)\s*$", row)
            if line and len(values) == 1 and len(re.findall(r"\bl\d+\b", row)) == 1:
                k = ("line", line[1], "roaming")
                actual = values[0] == "yes"
                if actual not in d[k]:
                    d[k].append(actual)
    if not titles:
        return d
    title_re = (
        r"(?<!\w)(?:"
        + "|".join(map(re.escape, sorted(titles, key=len, reverse=True)))
        + r")(?!\w)"
    )
    fields = r"\b(?:play counts?|plays|durations?|like counts?|likes)\b"

    def field(s):
        return (
            "seconds"
            if s.startswith("dur")
            else ("plays" if s.startswith("play") else "likes")
        )

    marks = list(re.finditer(title_re, t))
    last_cols = []
    for j, m in enumerate(marks):
        sid = titles[m[0]]
        stop = marks[j + 1].start() if j + 1 < len(marks) else len(t)
        seg = t[m.end() : stop]
        left = t[marks[j - 1].end() if j else 0 : m.start()]
        names = [field(x[0]) for x in re.finditer(fields, left)]
        tail = left.split("\n\n")[-1] if left.strip().endswith(":") else ""
        if tail == "" and left.strip().endswith(":"):
            tail = left.strip().splitlines()[-1]
        if tail and re.search(fields, tail):
            names = [field(x[0]) for x in re.finditer(fields, tail)]
        if names and len(set(names)) == len(names):
            last_cols = names
        if re.search(r"play counts:\s*-?\s*$", left):
            last_cols = ["plays"]
        seg = re.split(r"[;\n]|\}\s*,|\.\s+(?=[a-z])", seg)[0]
        seg = re.sub(
            r'^["\s]*(?:\(\s*(?:song\s*)?(?:id\s*[=:]?\s*)?' + re.escape(sid) + r"\s*\))",
            "",
            seg,
        )
        explicit = list(
            re.finditer(
                "(" + fields + r')(?:\s*\(?(?:seconds?|s)\)?)?[" :=\t]+(\d+)\s*s?\b',
                seg,
            )
        )
        if explicit:
            last_cols = [field(x[1]) for x in explicit]
            for x in explicit:
                add(("song", sid, field(x[1])), x[2])
            continue
        if not last_cols:
            continue
        nums = re.findall(r"(?<![a-z0-9.])(\d+)(?:s)?(?!\w|\.\d)", seg)
        if len(nums) == len(last_cols) and len(set(last_cols)) == len(last_cols):
            for k, v in zip(last_cols, nums):
                add(("song", sid, k), v)
    # Parallel arrays require a one-to-one song order established in the same answer.
    ids = [titles[m[0]] for m in marks]
    if ids and len(set(ids)) == len(ids):
        for h in re.finditer(
            r"(durations?|like counts?)(?: \((?:s|seconds)\))?\s*[:—]\s*((?:\d+,\s*)+\d+)\.?(?=\s|$)",
            t,
        ):
            nums = re.findall(r"\d+", h[2])
            if len(nums) == len(ids) and h.start() > marks[-1].end():
                for sid, v in zip(ids, nums):
                    add(("song", sid, field(h[1])), v)
    for part in t.split("\n\n"):
        h = re.match(r"(durations?|like counts?)(?: \((?:s|seconds)\))?\s*:\n", part)
        if not h:
            continue
        for pair in re.finditer(r"(?m)^- id (\d+): (\d+)$", part):
            if pair[1] in ids:
                add(("song", pair[1], field(h[1])), pair[2])
    return d


def key(label, obs):
    m = re.fullmatch(r"(economy|business) ([a-z]{3})-([a-z]{3})", label)
    if m:
        return ("fare", *m.groups())
    m = re.fullmatch(r"100 usd in ([a-z]{3})", label)
    if m:
        return ("fx", m[1])
    m = re.fullmatch(r"(?:playlist|album) song (\d+) (plays|seconds|likes)", label)
    if m:
        return ("song", *m.groups())
    m = re.fullmatch(r"(l\d+) (roaming)", label)
    if m:
        return ("line", *m.groups())
    singles = [k for k in obs if k[0] == "single"]
    if label == "plays" and len(singles) == 1:
        return singles[0]
    return None


def checks(r):
    o = r["oracle"]
    ov = o.get("overlay", {})
    q = [
        c
        for c in (ov if ov.get("answers") else o)["checks"]
        if c["check"].startswith("answer ")
    ]
    if not q:
        q = [dict(check="task fallback", status=("ok" if r["score"]["right"] else "fail"))]
    assert (
        len(q),
        sum(c["status"] == "ok" for c in q),
        sum(c["status"] == "review" for c in q),
    ) == tuple(r["score"][k] for k in ("asked", "right", "review"))
    return q


def extra(prompt, text, titles):
    a = text.lower().replace("**", "")
    out = {}
    if "roaming" in a:
        matches = re.findall(
            r"\b(l\d+)\b(?:\s*\([^()\n]*\))?\s*[:→–—-]\s*(enabled|disabled)\b", a
        )
        for key, value in matches:
            if len([v for k, v in matches if k == key]) == 1:
                out[key + " roaming"] = value == "enabled"
    if "play count per song:" in a or "duration (seconds)" in a:
        for field, heading in [
            ("playlist", "duration (seconds) and like count per song:"),
            ("album", "play count per song:"),
        ]:
            if a.count(heading) != 1:
                continue
            part = a.split(heading)[1].split('. album "')[0].strip().rstrip(".")
            parsed = {}
            for record in part.split("; "):
                m = re.fullmatch(
                    r"(.+?) \((?:song )?(\d+)\): (\d+)s, (\d+) likes"
                    if field == "playlist"
                    else r"(.+?) \((\d+)\): (\d+)",
                    record,
                )
                if not m or titles.get(m[1]) != m[2] or m[2] in parsed:
                    break
                parsed[m[2]] = m.groups()[2:]
            else:
                for sid, values in parsed.items():
                    for name, v in zip(
                        ["seconds", "likes"] if field == "playlist" else ["plays"],
                        values,
                    ):
                        out[f"{field} song {sid} {name}"] = int(v)
    fares = re.findall(
        r"the (economy|business) fare on (\d{4}-\d\d-\d\d) from ([a-z]{3}) to each of ([a-z]{3}(?:, [a-z]{3})+)",
        prompt.lower(),
    )
    if (
        len(fares) == 2
        and len({z[1:] for z in fares}) == 1
        and {z[0] for z in fares} == {"economy", "business"}
    ):
        _, date, origin, dests = fares[0]
        if a.count("business fares:") != 1 or re.findall(r"\b\d{4}-\d\d-\d\d\b", a) != [date]:
            return out
        prefix, section = a.split("business fares:")
        if not re.search(r"\b" + origin + r"\b", prefix):
            return out
        offers = re.findall(
            r"\b([a-z]{3}) \$?(\d+(?:\.\d{1,2})?)(?=,|\.|$)", section.split(". ")[0]
        )
        if sorted(k for k, v in offers) == sorted(dests.split(", ")):
            for k, v in offers:
                out[f"business {origin}-{k}"] = float(v)
    return out


def parallel_lists(text, titles):
    """Supplement only. Accept one unambiguous ID-title list and three aligned numeric arrays."""
    a = text.strip().lower()
    out = {}
    for scope in ["playlist", "album"]:
        parts = re.findall(
            r"\b"
            + scope
            + r' "[^"]+"[^\[\n]*?songs \[([^\]]+)\]: play counts = \[([\d, ]+)\]; durations \(s\) = \[([\d, ]+)\]; like counts = \[([\d, ]+)\]',
            a,
        )
        if len(parts) != 1:
            continue
        songs, *columns = parts[0]
        tokens = [re.fullmatch(r"(\d+) (.+)", item.strip()) for item in songs.split(",")]
        if not all(m and titles.get(m[2]) == m[1] for m in tokens):
            continue
        ids = [m[1] for m in tokens]
        if len(ids) != len(set(ids)):
            continue
        values = [[v.strip() for v in col.split(",")] for col in columns]
        if not all(len(col) == len(ids) and all(v.isdigit() for v in col) for col in values):
            continue
        for key, col in zip(["plays", "seconds", "likes"], values):
            for sid, v in zip(ids, col):
                out[f"{scope} song {sid} {key}"] = int(v)
    return out


def ordered(prompt, answer):
    q = prompt.lower().rsplit("tell me:", 1)[-1].strip().rstrip(".")
    a = answer.lower().strip()
    fields = {}
    # Only accept a strictly ordered, fully specified, one-to-one list of different fields.
    specs = [
        (r"the volume of my .+? player", "volume"),
        (r"how many times song \d+ has been played", "plays"),
        (r"the email of my .+? account", "account"),
    ]
    labels = [
        next((label for regex, label in specs if re.fullmatch(regex, s.strip())), None)
        for s in q.split(",")
    ]
    values = [s.strip() for s in a.split(",")]
    if len(labels) == len(values) == len(set(labels)) == 3 and None not in labels:
        if all(
            re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[a-z]+" if k == "account" else r"\d+", v)
            for k, v in zip(labels, values)
        ):
            fields.update({k: int(v) for k, v in zip(labels, values) if k != "account"})
    # Require a unique, shared departure and travel date in the request and one explicit matching header.
    lines = re.findall(
        r"the (economy|business) fare on (\d{4}-\d\d-\d\d) from ([a-z]{3}) to each of ([a-z]{3}(?:, [a-z]{3})+)",
        q,
    )
    if (
        len(lines) == 2
        and len({t[1:] for t in lines}) == 1
        and {t[0] for t in lines} == {"economy", "business"}
    ):
        _, date, origin, dests = lines[0]
        if f"({origin}, {date})" not in a or re.search(
            r"\b(?:not|except|unavailable|unknown|maybe|instead|incorrect)\b", a
        ):
            return fields
        if len(set(re.findall(r"\b\d{4}-\d\d-\d\d\b", a)) | {date}) != 1:
            return fields
        for cls, _, _, _ in lines:
            blocks = re.findall(
                r"\b"
                + cls
                + r" fares:\s*((?:[a-z]{3} \$[\d,]+(?:\.\d{1,2})?(?:\s+|(?=\.|$)))+)",
                a,
            )
            if len(blocks) != 1:
                continue
            parsed = re.findall(
                r"\b([a-z]{3}) \$((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)(?=, |\.| |$)",
                blocks[0] + " ",
            )
            if sorted(k for k, v in parsed) != sorted(dests.split(", ")):
                continue
            for k, v in parsed:
                fields[cls + " " + origin + "-" + k] = float(v.replace(",", ""))
    return fields


def album(text, titles):
    blocks = re.findall(
        r"^album [^\n]*play count per song:\s*\n((?:- .+? \(\d+\): \d+(?:\n|$))+)",
        text.strip().lower(),
        re.MULTILINE,
    )
    if len(blocks) != 1:
        return {}
    rows = re.findall(r"^- (.+?) \((\d+)\): (\d+)$", blocks[0], re.MULTILINE)
    if len(set(sid for title, sid, value in rows)) != len(rows) or not all(
        titles.get(title) == sid for title, sid, value in rows
    ):
        return {}
    return {"album song " + sid + " plays": int(value) for _, sid, value in rows}


def titled_lines(text, titles):
    import re

    fields = {}
    for section in re.split(r"\n\s*\n", text.lower()):
        lines = section.strip().splitlines()
        if not lines:
            continue
        head = lines[0]
        if head.startswith("playlist ") and head.endswith(
            "title (id): duration(s), like_count"
        ):
            kind, keys, pat = (
                "playlist",
                ["seconds", "likes"],
                r"- (.+?) \((\d+)\): (\d+)s, (\d+) likes",
            )
        elif head.startswith("playlist ") and head.endswith("duration / like count per song:"):
            kind, keys, pat = (
                "playlist",
                ["seconds", "likes"],
                r"- (.+?) \((\d+)\): (\d+)\s*s, likes (\d+)",
            )
        elif head.startswith("album ") and head.endswith("title (id): play_count"):
            kind, keys, pat = "album", ["plays"], r"- (.+?) \((\d+)\): (\d+)"
        else:
            continue
        for line in lines[1:]:
            m = re.fullmatch(pat, line.strip())
            if not m or titles.get(m[1]) != m[2]:
                continue
            for key, v in zip(keys, m.groups()[2:]):
                label = f"{kind} song {m[2]} {key}"
                if label in fields:
                    return {}
                fields[label] = int(v)
    return fields


def evaluate(path, row, prompts, credited=None):
    questions = checks(row)
    titles = catalog(path)
    cache = {}
    verified = 0
    for item in questions:
        if item["status"] != "review":
            continue
        match = re.fullmatch(r"answer turn (\d+) (.*)", item["check"])
        if not match:
            continue
        i = int(match[1])
        label = match[2].lower()
        if i not in cache:
            text = row["turn_answers"][i]
            prompt = prompts[i] if prompts else ""
            cache[i] = (
                extract(text, titles),
                {
                    **ordered(prompt, text),
                    **album(text, titles),
                    **extra(prompt, text, titles),
                    **parallel_lists(text, titles),
                    **titled_lines(text, titles),
                },
            )
        primary, mapping = cache[i]
        values = primary.get(key(label, primary), [])
        want = item["want"]
        ok = (
            len(values) == 1
            and type(want) in [int, float, bool]
            and (type(want) is bool) == (type(values[0]) is bool)
            and abs(values[0] - want) < 1e-8
        )
        if ok or (label in mapping and mapping[label] == want):
            verified += 1
            if credited is not None:
                credited.add(item["check"])
    return row["score"]["right"] + verified, len(questions)
