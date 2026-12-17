"""Live public song lookup. Historical titles are routing hints only."""

from bulk import Batch, ONE, MANY, FIELDS, positive


def window(ids):
    # IDs predict locality, never membership. Every returned row must prove its ID.
    for n in range(max(ids) - min(ids) + 1, 21):
        i = (min(ids) - 1) // n
        if max(ids) <= (i + 1) * n:
            return dict(page_index=i, page_limit=n)


def fetch_rows(result, wanted):
    if not isinstance(result, list) or len(result) > 20:
        return {}
    byid = {}
    for x in result:
        if (
            not isinstance(x, dict)
            or set(x) != FIELDS
            or not positive(x["song_id"])
            or x["song_id"] in byid
            or not isinstance(x["title"], str)
            or type(x["play_count"]) != int
            or x["play_count"] < 0
        ):
            return {}
        byid[x["song_id"]] = x
    return {i: byid[i] for i in wanted if i in byid}


def combine(ids, titles, rank):
    if rank and 3 <= len(ids) <= 12 and all(titles.get(i) for i in ids):
        q = " ".join(titles[i] for i in ids)
        if len(q) <= 512:
            return [(len(ids), dict(query=q, page_limit=20))]
    result = []
    while ids:
        for k in range(min(20, len(ids)), 1, -1):
            a = window(ids[:k])
            if a:
                result.append((k, a))
                break
        else:
            k = 1
            result.append((1, None))
        ids = ids[k:]
    return result


class SearchBatch(Batch):
    def __init__(self, mode, state):
        super().__init__(mode)
        self.state = state
        self.layout = None
        self.skip = False

    def plan(self, calls):
        if self.skip:
            self.skip = False
            return calls
        current = super().plan(calls)
        if not self.state.ready or not current or self.retry or self.state.off:
            return current
        if any(
            c["name"] != ONE
            and not (self.pending and self.pending[0] == "album" and c["name"] == MANY)
            for c in current
        ):
            return current
        singles = [c for c in current if c["name"] == ONE]
        if len(singles) < 2 or any(
            set(c) - {"name", "arguments", "as"} or set(c["arguments"]) != {"song_id"}
            for c in singles
        ):
            return current
        ids = [c["arguments"]["song_id"] for c in singles]
        if not all(map(positive, ids)) or len(set(ids)) != len(ids):
            return current
        output = []
        layout = []
        i = 0
        while i < len(current):
            if current[i]["name"] != ONE:
                output.append(current[i])
                layout.append(1)
                i += 1
                continue
            j = i
            while j < len(current) and current[j]["name"] == ONE:
                j += 1
            group = [c["arguments"]["song_id"] for c in current[i:j]]
            for k, a in combine(group, self.state.titles, self.state.rank):
                output.append(dict(name=MANY, arguments=a) if a else current[i])
                layout.append(k)
                if a:
                    self.state.stats["rank" if "query" in a else "windows"] += 1
                i += k
        if len(output) < len(current):
            self.layout = (current, layout)
        return output

    def restore(self, calls, results):
        layout, self.layout = self.layout, None
        if layout:
            original, widths = layout
            vals = []
            i = 0
            for width, r in zip(widths, results, strict=True):
                if width == 1:
                    vals.append(r)
                else:
                    ids = [c["arguments"]["song_id"] for c in original[i : i + width]]
                    rows = fetch_rows(r, ids)
                    if len(rows) != width:
                        # No partial delivery. Reissue the original logical read group.
                        self.state.off = True
                        self.state.stats["miss"] += 1
                        self.skip = True
                        if self.pending:
                            original = self.pending[1]
                        self.pending = None
                        return [], [], original
                    vals.extend(rows[n] for n in ids)
                i += width
            calls, results = original, vals
        real, values, retry = super().restore(calls, results)
        if self.state.ready:
            for c, r in zip(real, values, strict=True):
                if (
                    c["name"] == ONE
                    and isinstance(r, dict)
                    and set(r) == FIELDS
                    and r.get("song_id") == c["arguments"].get("song_id")
                ):
                    title = r["title"]
                    if (
                        isinstance(title, str)
                        and title.isprintable()
                        and 0 < len(title) <= 128
                    ):
                        self.state.titles[r["song_id"]] = title
        return real, values, retry
