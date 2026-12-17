"""Opt-in client adapter for unordered AppWorld collection queries only.

Callers must explicitly opt into a collection snapshot. Never pass a sequence of
separate observations, actions, or point queries with independent auth semantics.
A plan lives for one decision. No result from a prior turn is served.
"""

import json
from dataclasses import dataclass

SONG = "spotify__show_song"
ALBUMS = "spotify__show_album_library"
SEARCH = "spotify__search_songs"
PAGES = "spotify__show_playlist_library"


@dataclass
class Group:
    call: dict
    originals: list
    kind: str = "single"

    def unpack(self, reply):
        if self.kind == "single":
            return [reply]
        if not isinstance(reply, list) or not all(
            isinstance(row, dict) for row in reply
        ):
            return None
        if self.kind == "pages":
            if len(reply) > 5 * len(self.originals) or any(
                type(i.get("playlist_id")) is not int for i in reply
            ):
                return None
            return [reply[n * 5 : n * 5 + 5] for n in range(len(self.originals))]
        by_id = {s.get("song_id"): s for s in reply if type(s.get("song_id")) is int}
        ids = [c["arguments"]["song_id"] for c in self.originals]
        needed = {
            "title",
            "duration",
            "like_count",
            "play_count",
            "artists",
            "review_count",
            "rating",
            "release_date",
            "genre",
            "shareable_link",
        }
        if (
            len(by_id) != len(reply)
            or not set(ids) <= by_id.keys()
            or any(
                s.get("album_id") != self.call["arguments"]["album_id"]
                or not needed <= s.keys()
                for s in reply
            )
        ):
            return None
        return [by_id[i] for i in ids]


def singleton(call):
    return Group(call, [call])


def plan(calls, albums, *, unordered=False, search_available=False):
    if not unordered or not all(c["name"].startswith("spotify__show_") for c in calls):
        return list(map(singleton, calls))
    groups = []
    i = 0
    while i < len(calls):
        first = calls[i]
        if first["name"] == PAGES:
            start = first["arguments"].get("page_index")
            if type(start) is int and start >= 0:
                for size in (4, 3, 2):
                    block = calls[i : i + size]
                    if (
                        start % size == 0
                        and len(block) == size
                        and all(
                            v["name"] == PAGES
                            and v["arguments"] == {"page_index": start + k}
                            and type(v["arguments"]["page_index"]) is int
                            for k, v in enumerate(block)
                        )
                    ):
                        groups.append(
                            Group(
                                dict(
                                    name=PAGES,
                                    arguments=dict(
                                        page_index=start // size, page_limit=5 * size
                                    ),
                                ),
                                block,
                                "pages",
                            )
                        )
                        break
                else:
                    groups.append(singleton(first))
                i += len(groups[-1].originals)
                continue
        if search_available and first["name"] == SONG:
            for a in albums:
                if not isinstance(a, dict) or type(a.get("album_id")) is not int:
                    continue
                ids = a.get("song_ids")
                if (
                    not isinstance(ids, list)
                    or not 2 <= len(ids) <= 20
                    or not all(type(s) is int for s in ids)
                    or len(set(ids)) != len(ids)
                ):
                    continue
                block = calls[i : i + len(ids)]
                if not all(
                    c["name"] == SONG
                    and set(c["arguments"]) == {"song_id"}
                    and type(c["arguments"]["song_id"]) is int
                    for c in block
                ):
                    continue
                if {c["arguments"]["song_id"] for c in block} == set(ids):
                    groups.append(
                        Group(
                            dict(
                                name=SEARCH,
                                arguments=dict(album_id=a["album_id"], page_limit=20),
                            ),
                            block,
                            "album",
                        )
                    )
                    break
            else:
                groups.append(singleton(first))
        else:
            groups.append(singleton(first))
        i += len(groups[-1].originals)
    return groups


class PlannedReader:
    """Adapt one collection consumer to real MCP tools before requests are issued.

    Expands each batch reply into ordered views only for that consumer. The host
    logs, bills and audits the physical calls. Missing results fall back to the
    requested singles. Works with a single stream of non-interleaved decisions.
    """

    def __init__(self, consumer, enabled):
        self.consumer = consumer
        self.enabled = enabled
        self.pending = []
        self.views = []
        self.samples = []
        self.batches = []
        self.fallbacks = 0

    def __call__(self, model, context, trace, **kw):
        head, raw = context.split("Conversation:\n", 1)
        messages = json.loads(raw)
        albums = []
        if self.pending:
            results = [
                json.loads(m["content"])["result"]
                for m in messages
                if m["role"] == "tool"
            ][-len(self.pending) :]
            missing = []
            for (pos, group), value in zip(self.pending, results, strict=True):
                unpacked = group.unpack(value)
                if unpacked is None:
                    self.fallbacks += 1
                    missing.extend(
                        (pos + k, singleton(c)) for k, c in enumerate(group.originals)
                    )
                    continue
                self.views[pos : pos + len(unpacked)] = list(
                    zip(group.originals, unpacked)
                )
            if missing:
                self.pending = missing
                return (
                    dict(calls=[g.call for p, g in missing], done=False, answer=""),
                    {},
                )
            # The fixed reference reader uses only the last N tool results.
            # The host retains the original physical trace and contract.
            for action, value in self.views:
                name = action["name"]
                if name == ALBUMS and isinstance(value, list):
                    albums = value
                if name in (PAGES, SONG):
                    self.samples.append((action, value))
            messages = [m for m in messages if m["role"] != "tool"]
            messages.extend(
                dict(role="tool", content=json.dumps(dict(name=c["name"], result=v)))
                for c, v in self.views
            )
            context = head + "Conversation:\n" + json.dumps(messages)
        response, usage = self.consumer(model, context, trace, **kw)
        calls = response["calls"]
        groups = plan(
            calls, albums, unordered=self.enabled, search_available=SEARCH in head
        )
        self.pending = []
        self.views = [None] * len(calls)
        pos = 0
        for group in groups:
            if group.kind != "single":
                self.batches.append(group.kind)
            self.pending.append((pos, group))
            pos += len(group.originals)
        return {**response, "calls": [g.call for g in groups]}, usage
