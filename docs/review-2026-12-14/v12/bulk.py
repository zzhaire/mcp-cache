"""Use only existing AppWorld Spotify endpoints within one unordered read batch."""

from collections import Counter

LIB = "spotify__show_playlist_library"
ALBUM = "spotify__show_album_library"
ONE = "spotify__show_song"
MANY = "spotify__search_songs"
FIELDS = {
    "song_id",
    "title",
    "album_id",
    "duration",
    "artists",
    "release_date",
    "genre",
    "play_count",
    "rating",
    "like_count",
    "review_count",
    "shareable_link",
}


def positive(i):
    return type(i) is int and i > 0


def pages(calls):
    if len(calls) < 2:
        return
    size = min(4, len(calls))
    start = calls[0]["arguments"].get("page_index")
    if type(start) is not int or start < 0:
        return
    while size > 1 and (start % size or len(calls) % size):
        size -= 1
    if size < 2 or any(
        c != {"name": LIB, "arguments": {"page_index": start + i}}
        or type(c["arguments"]["page_index"]) is not int
        for i, c in enumerate(calls)
    ):
        return
    return [
        dict(name=LIB, arguments=dict(page_index=i // size, page_limit=5 * size))
        for i in range(start, start + len(calls), size)
    ]


def album_group(calls, albums):
    """Use only the immediately preceding live album membership, never old songs."""
    if not isinstance(albums, list) or not all(isinstance(r, dict) for r in albums):
        return
    if any(c["name"] not in (ONE, "spotify__show_volume") for c in calls):
        return
    if any(c["name"] != ONE and c["arguments"] for c in calls):
        return
    ids = [c["arguments"].get("song_id") for c in calls]
    if any(
        set(c) - {"as", "name", "arguments"}
        or set(c["arguments"]) != {"song_id"}
        or not positive(s)
        for c, s in zip(calls, ids)
        if c["name"] == ONE
    ):
        return
    songs = [s for s in ids if s is not None]
    if len(set(songs)) != len(songs):
        return
    candidates = []
    for row in albums:
        group = row.get("song_ids")
        a = row.get("album_id")
        if (
            not positive(a)
            or not isinstance(group, list)
            or not 2 <= len(group) <= 20
            or not all(map(positive, group))
            or len(set(group)) != len(group)
        ):
            continue
        indices = [i for i, s in enumerate(ids) if s in group]
        if len(indices) == len(group) and indices == list(
            range(indices[0], indices[0] + len(group))
        ):
            candidates.append((indices[0], len(group), a))
    if len(candidates) == 1:
        return candidates[0]


def unpack(rows, aid, ids):
    if not isinstance(rows, list) or len(rows) != len(ids):
        return
    if not all(
        isinstance(r, dict)
        and set(r) == FIELDS
        and positive(r["song_id"])
        and positive(r["album_id"])
        and r["album_id"] == aid
        for r in rows
    ):
        return
    by_id = {r["song_id"]: r for r in rows}
    if len(by_id) == len(ids) and set(by_id) == set(ids):
        return [by_id[i] for i in ids]


class Batch:
    def __init__(self, mode):
        self.mode = mode
        self.stats = Counter()
        self.pending = None
        self.albums = None
        self.retry = False

    def plan(self, calls):
        albums, self.albums = self.albums, None
        if self.retry or not calls or self.mode == "base":
            self.retry = False
            return calls
        if self.mode in ("pages", "both") and calls[0]["name"] == LIB:
            group = pages(calls)
            if group:
                self.pending = ("pages", calls, None)
                self.stats["pages"] += 1
                return group
        if self.mode in ("album", "both"):
            m = album_group(calls, albums)
            if m:
                start, n, aid = m
                self.pending = ("album", calls, m)
                self.stats["album"] += 1
                return (
                    calls[:start]
                    + [dict(name=MANY, arguments=dict(album_id=aid, page_limit=n))]
                    + calls[start + n :]
                )
        return calls

    def restore(self, calls, results):
        """Return logical observations in caller order. Retry unverified groups via normal dispatch."""
        pending, self.pending = self.pending, None
        if pending is None:
            for c, r in zip(calls, results, strict=True):
                if c["name"] == ALBUM and not c["arguments"] and isinstance(r, list):
                    self.albums = r
            return calls, results, []
        kind, old, m = pending
        if kind == "pages":
            # AppWorld uses deterministic offset/limit; a short final page can be empty.
            if len(calls) == len(results) and all(
                isinstance(r, list)
                and len(r) <= c["arguments"]["page_limit"]
                and all(
                    isinstance(x, dict)
                    and positive(x.get("playlist_id"))
                    and isinstance(x.get("song_ids"), list)
                    for x in r
                )
                for c, r in zip(calls, results)
            ):
                pieces = [
                    r[i : i + 5]
                    for c, r in zip(calls, results)
                    for i in range(0, c["arguments"]["page_limit"], 5)
                ]
                return old, pieces, []
            self.retry = True
            self.stats["fallback"] += 1
            return [], [], old
        i, n, aid = m
        ids = [c["arguments"]["song_id"] for c in old[i : i + n]]
        ordered = unpack(results[i], aid, ids)
        if ordered is not None:
            return old, results[:i] + ordered + results[i + 1 :], []
        self.retry = True
        self.stats["fallback"] += 1
        return (
            calls[:i] + calls[i + 1 :],
            results[:i] + results[i + 1 :],
            old[i : i + n],
        )
