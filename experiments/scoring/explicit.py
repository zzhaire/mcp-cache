import collections
import re


def explicit(s):
    values = collections.defaultdict(set)
    # Read the named columns in their stated order. Do not infer this from the gold answers.
    types = {
        "play count": "plays",
        "plays": "plays",
        "duration": "seconds",
        "duration sec": "seconds",
        "duration s": "seconds",
        "duration seconds": "seconds",
        "like count": "likes",
        "likes": "likes",
    }
    schemas = set()
    for header in re.findall(r"\(([^()\n]{5,70})\)", s):
        columns = tuple(types.get(k.strip()) for k in header.split(","))
        if len(columns) == 3 and set(columns) == {"plays", "likes", "seconds"}:
            schemas.add(columns)
    if len(schemas) == 1:
        schema = next(iter(schemas))
        for m in re.finditer(
            r"(?:^|[;:\n])\s*(?:song\s*)?(\d+)\s*[:=]\s*(\d+),\s*(\d+),\s*(\d+)(?=;|\.(?:\s|$)|\s*$)",
            s,
            re.MULTILINE,
        ):
            for col, v in zip(schema, m.groups()[1:]):
                values[m[1], col].add(int(v))
    # Ordered columns are admissible only with an explicit one-to-one ID order in that answer.
    ids = re.findall(r"\bsong (\d+)\b", s)
    if len(ids) > 1 and len(set(ids)) == len(ids):
        tail = s[s.rindex("song " + ids[-1]) :]
        for col in re.finditer(
            r"\b(durations?|like counts?|play counts?)(?: \((?:s|seconds)\))?\s*[-:—]\s*((?:\d+,\s*)+\d+)(?=\.(?:\s|$)|;|\s*$)",
            tail,
        ):
            vs = re.findall(r"\d+", col[2])
            if len(vs) == len(ids):
                key = {
                    "duration": "seconds",
                    "like count": "likes",
                    "play count": "plays",
                }[col[1].rstrip("s")]
                for sid, v in zip(ids, vs):
                    values[sid, key].add(int(v))
    # Column headings followed by explicit entity/value pairs.
    for h in re.finditer(
        r"\b(play counts?|plays|durations?|like counts?|likes)(?:\s*\((?:s|seconds)\))?\s*[:—-]\s*([^;\n.]+)",
        s,
    ):
        col = (
            "plays"
            if h[1].startswith("play")
            else "seconds"
            if h[1].startswith("duration")
            else "likes"
        )
        for x in re.finditer(
            r"(?:\((\d+)\)|\[(\d+)\]|(?:^|,\s*)(\d+))\s*=\s*(\d+)(?=\s*,|\s*$)", h[2]
        ):
            values[x[1] or x[2] or x[3], col].add(int(x[4]))
    return values
