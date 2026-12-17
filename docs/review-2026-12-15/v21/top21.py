"""Compute the winner from current authorized playlist membership and live public rows."""

from math import isqrt
from plan21 import Plan, call, LIB, MANY, ONE, positive

PLAY = "spotify__play_music"
MODES = {"linear", "rank", "rapid", "anchor"}


class Top(Plan):
    def __init__(self, q, tools, mode, stats):
        super().__init__(q, tools, "scan" if mode == "rapid" else "base", stats)
        self.method = mode
        self.rank_start = False
        self.probe = None
        self.winner = None
        self.match = set()
        self.used = False

    def before(self, calls, a):
        if not calls or not self.goal or self.goal[0] != "play":
            return calls
        if calls[0]["name"] == LIB:
            return super().before(calls, a)
        if len(self.match) != 1 or not self.target:
            if any(c["name"] == PLAY for c in calls):
                raise RuntimeError("playlist not uniquely resolved")
            return calls
        if (
            len(calls) == 1
            and calls[0]["name"] == PLAY
            and set(calls[0]["arguments"]) == {"song_id"}
        ):
            if not self.winner and self.target <= set(self.played):
                best = max(self.played[i] for i in self.target)
                top = [i for i in self.target if self.played[i] == best]
                if len(top) == 1:
                    self.winner = top[0]
            if not self.winner:
                raise RuntimeError("no unique winner proven")
            self.used = True
            self.stats["selected"] += 1
            return [call(PLAY, song_id=self.winner)]
        if self.method == "linear" or not all(
            c["name"] == ONE
            and not c.get("as")
            and c["arguments"].get("song_id") in self.target
            for c in calls
        ):
            return calls
        if self.winner:
            return []
        if self.rank_start or MANY not in self.tools or len(calls) < 4:
            return calls
        if not a or a.lab_contract.get(MANY, {}).get("principal", True) is not None:
            return calls
        self.rank_start = True
        self.probe = calls
        # A prefix is optional and consumes part of the same per-decision request budget.
        self.lead = int(self.method == "anchor")
        n = min(len(calls) - self.lead - 1, isqrt(len(self.target)))
        return calls[: self.lead] + [
            call(MANY, page_index=i, page_limit=20, sort_by="-play_count")
            for i in range(n)
        ]

    def after(self, calls, results):
        if self.probe is None:
            for c, v in zip(calls, results):
                if (
                    c["name"] == LIB
                    and self.goal
                    and self.goal[0] == "play"
                    and isinstance(v, list)
                ):
                    self.match.update(
                        r["playlist_id"]
                        for r in v
                        if isinstance(r, dict)
                        and r.get("title") == self.goal[1]
                        and positive(r.get("playlist_id"))
                    )
            return super().after(calls, results)
        old, self.probe = self.probe, None
        pages = results[self.lead :]
        pick = intersection(pages, self.target)
        if pick:
            self.stats["sorted"] += 1
            self.winner = pick
            return calls, results, []
        self.stats["fallback"] += 1
        self.observe(calls[: self.lead], results[: self.lead])
        return calls, results, old[self.lead :]


def intersection(pages, target):
    seen = set()
    last = None
    best = None
    for page in pages:
        if not isinstance(page, list) or not 0 < len(page) <= 20:
            return
        for r in page:
            if not isinstance(r, dict):
                return
            i, p = r.get("song_id"), r.get("play_count")
            if (
                not positive(i)
                or i in seen
                or type(p) != int
                or p < 0
                or (last is not None and p > last)
            ):
                return
            seen.add(i)
            if i in target:
                if best is None:
                    best = (i, p)
                elif best[1] == p:
                    return
            last = p
        if best and best[1] > last:
            return best[0]
        if len(page) < 20:
            return
