"""Current-goal physical planning. No task metadata or cross-turn query results."""

import re
from functools import lru_cache
from bulk import LIB, ONE, MANY, ALBUM, positive
from group import fetch_rows, window


def call(n, **kw):
    return dict(name=n, arguments=kw)


def intent(q):
    # Require a collection-level objective. Explicit per-item checks never qualify.
    if re.search(
        r"\b(?:in order|before each|after each|pages?|individually|sequentially|one by one|again|then|separately|first check)\b",
        q,
        re.I,
    ):
        return None
    ask = re.search(
        r"(?:^|\. )Play the most listened to song on Spotify from my ([^.?]+) playlist\.$",
        q,
    )
    if ask:
        return ("play", ask[1])
    question = re.split("tell me: ", q, flags=re.I)[-1]
    pattern = r'the (?:play count|duration in seconds|like count) of each song in (?:my Spotify playlist "[^"]+"|the album "[^"]+" in my Spotify library)'
    if question.endswith(".") and all(
        re.fullmatch(pattern, s) or s == "the volume of my Spotify player"
        for s in question[:-1].split("; ")
    ):
        return ("collection", question)
    return None


def required_app(q):
    question = re.split("tell me: |tell me the current values: ", q, flags=re.I)[-1]
    if question == "my Venmo balance.":
        return "venmo"
    if question.endswith(".") and all(
        re.fullmatch(
            r"the volume of my Spotify player|how many times song [0-9]+ has been played|the email of my spotify account",
            s,
        )
        for s in question[:-1].split(", ")
    ):
        return "spotify"


def signed(a, app):
    return (
        a is not None
        and bool(a.tokens.get(app))
        and app in a.runtime.refreshers
        and a.runtime._authorized_until.get(app, 0) > a.runtime.clock()
    )


def cover(ids, albums):
    """Minimize calls for current IDs under predicted page offsets and exact album groups.
    Output membership is proven on the response, never inferred from rank."""
    ids = sorted(ids)

    @lru_cache(None)
    def solve(i):
        if i == len(ids):
            return (0, 0, [])
        opts = []
        for j in range(i + 1, min(len(ids), i + 20) + 1):
            block = tuple(ids[i:j])
            if len(block) == 1:
                op = call(ONE, song_id=block[0])
            elif block in albums:
                op = call(MANY, album_id=albums[block], page_limit=len(block))
            elif args := window(block):
                op = call(MANY, **args)
            else:
                continue
            cost, rows, suffix = solve(j)
            opts.append(
                (
                    1 + cost,
                    rows + op["arguments"].get("page_limit", 1),
                    [(op, block)] + suffix,
                )
            )
        return min(opts, key=lambda x: x[:2])

    return solve(0)[2]


class Plan:
    def __init__(self, q, tools, mode, stats):
        self.q = q
        from resolve21 import Resolver

        self.resolver = Resolver(q, stats)
        self.goal = intent(q)
        self.mode = mode
        self.stats = stats
        self.end = None
        self.albums = {}
        self.members = set()
        self.tools = tools
        self.pending = None
        self.block = False
        self.target = set()
        self.played = {}

    def before(self, calls, a):
        if not calls or self.block or self.mode == "base":
            return calls
        if self.mode in ("direct", "combo") and self.resolver.names:
            return self.resolver.rewrite(calls, a)
        if self.mode in ("auth", "full", "direct", "combo"):
            app = required_app(self.q)
            if (
                app
                and signed(a, app)
                and len(calls) == 1
                and calls[0]
                in [
                    call("supervisor__show_profile"),
                    call("supervisor__show_account_passwords"),
                ]
            ):
                # Skip discovery only if an authenticated session for this app already exists.
                self.stats["discovery"] += 1
                return []
        if not self.goal or self.mode == "auth":
            return calls
        if self.goal[0] == "play" and all(c["name"] == LIB for c in calls):
            indices = [c["arguments"].get("page_index") for c in calls]
            if not all(
                type(i) == int and i >= 0 and c == call(LIB, page_index=i)
                for i, c in zip(indices, calls)
            ):
                return calls
            if indices != list(range(indices[0], indices[0] + len(calls))):
                return calls
            if self.end is not None and indices[0] >= self.end:
                self.stats["exhausted"] += len(calls)
                return []
            if self.mode in ("prefix", "terminal"):
                return calls
            if len(indices) >= 4 and indices[0] % 4 == 0:
                self.pending = ("scan", calls, None)
                return [call(LIB, page_index=indices[0] // 4, page_limit=20)]
        if self.mode in ("scan", "terminal"):
            return calls
        if not {ONE, MANY} <= self.tools or a is None:
            return calls
        if not all(
            a.lab_contract.get(n, {}).get("kind") == "read"
            and a.lab_contract[n].get("principal", True) is None
            and a.lab_contract[n].get("app") == "spotify"
            for n in (ONE, MANY)
        ):
            return calls
        singles = [c for c in calls if c["name"] == ONE]
        if len(singles) < 2 or any(
            c["name"] not in (ONE, "spotify__show_volume") for c in calls
        ):
            return calls
        ids = [c["arguments"].get("song_id") for c in singles]
        if any(
            set(c) - {"as", "arguments", "name"} or set(c["arguments"]) != {"song_id"}
            for c in singles
        ):
            return calls
        if (
            not all(map(positive, ids))
            or len(set(ids)) != len(ids)
            or not set(ids) <= self.members
        ):
            return calls
        if calls[: len(ids)] != singles:
            return calls
        if self.goal[0] == "play" and not set(ids) <= self.target:
            return calls
        if self.mode == "prefix":
            # Preserve the first live point read as an ordering boundary.
            layout = [(call(ONE, song_id=ids[0]), (ids[0],))] + cover(
                ids[1:], self.albums
            )
        else:
            layout = cover(ids, self.albums)
        if len(layout) >= len(ids):
            return calls
        self.pending = ("songs", calls, layout)
        return [c for c, g in layout] + calls[len(ids) :]

    def observe(self, calls, values):
        for c, v in zip(calls, values, strict=True):
            if c["name"] in (LIB, ALBUM) and isinstance(v, list):
                if (
                    self.mode in ("prefix", "terminal")
                    and c["name"] == LIB
                    and len(v) < 5
                    and self.goal
                    and self.goal[0] == "play"
                ):
                    self.end = c["arguments"].get("page_index", 0) + 1
                for row in v:
                    if not isinstance(row, dict):
                        continue
                    ids = row.get("song_ids")
                    if (
                        not isinstance(ids, list)
                        or not ids
                        or not all(map(positive, ids))
                    ):
                        continue
                    self.members.update(ids)
                    if c["name"] == ALBUM and positive(row.get("album_id")):
                        self.albums[tuple(sorted(ids))] = row["album_id"]
                    if (
                        self.goal
                        and self.goal[0] == "play"
                        and row.get("title") == self.goal[1]
                    ):
                        self.target.update(ids)
            if (
                c["name"] == ONE
                and isinstance(v, dict)
                and positive(v.get("song_id"))
                and type(v.get("play_count")) == int
            ):
                self.played[v["song_id"]] = v["play_count"]

    def after(self, calls, values):
        if self.mode in ("direct", "combo") and self.resolver.names:
            return self.resolver.result(calls, values)
        if self.pending is None:
            self.observe(calls, values)
            return calls, values, []
        kind, orig, groups = self.pending
        self.pending = None
        if kind == "scan":
            rows = values[0]
            if (
                isinstance(rows, list)
                and len(rows) <= 20
                and all(
                    isinstance(r, dict)
                    and positive(r.get("playlist_id"))
                    and isinstance(r.get("song_ids"), list)
                    for r in rows
                )
            ):
                self.observe(calls, values)
                if len(rows) < 20:
                    self.end = orig[0]["arguments"]["page_index"] + 4
                retry = orig[4:] if len(rows) == 20 else []
                self.stats["scan"] += len(orig) - 1 - len(retry)
                return calls, values, retry
        else:
            found = {}
            for (_, block), value in zip(groups, values):
                data = fetch_rows(value if len(block) > 1 else [value], block)
                found.update(data)
            singles = [c for c in orig if c["name"] == ONE]
            if len(found) == len(singles):
                ordered = [found[c["arguments"]["song_id"]] for c in singles] + values[
                    len(groups) :
                ]
                self.stats["cover"] += len(orig) - len(calls)
                self.observe(orig, ordered)
                return orig, ordered, []
        self.block = True
        self.stats["fallback"] += 1
        return [], [], orig
