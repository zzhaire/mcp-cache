"""Observe a ranked prefix, then cross-check a second traversal before dispatch.
All ranking and recovery requests go through the original Host."""

import re
from math import isqrt
from plan21 import signed
from top21 import Top, ONE, PLAY, MANY, call, intersection
from engine22 import Stage as Prior
from bind22 import VerifyTwice


def rank(i):
    return call(MANY, page_index=i, page_limit=20, sort_by="-play_count")


def prove(first, reverse, target):
    # Second scan checks the head both before and after the tail.
    if (
        not first
        or len(reverse) != len(first) + 1
        or first[0] != reverse[0]
        or first != reverse[1:][::-1]
    ):
        return None
    return intersection(first, target)


class CrossCheck(VerifyTwice):
    def __init__(self, text, tools, stats):
        super().__init__(text, tools, stats)
        self.first = None
        self.stage = "start"

    def before(self, calls, a):
        if self.stage != "start":
            return calls
        if not (
            len(calls) == 1
            and calls[0]["name"] == PLAY
            and set(calls[0]["arguments"]) == {"song_id"}
            and len(self.match) == 1
            and self.target
            and self.target <= self.played.keys()
            and MANY in self.tools
            and a
            and a.lab_contract.get(MANY, {}).get("principal", True) is None
        ):
            return Top.before(self, calls, a)
        self.stage = "forward"
        self.action = calls
        self.n = min(6, isqrt(len(self.target)))
        return [rank(i) for i in range(self.n)]

    def prove(self, pages):
        return prove(self.first, pages, self.target)

    def after(self, calls, values):
        if self.stage == "forward":
            self.first = values
            self.probe = [call(ONE, song_id=i) for i in sorted(self.target)]
            self.stage = "back"
            return calls, values, [rank(0)] + [rank(i) for i in reversed(range(self.n))]
        if self.stage == "back":
            self.probe = None
            if self.bound:
                assert calls[-1] == call(PLAY, song_id=self.bound)
                self.stats["sorted"] += 1
                self.stage = "done"
                return calls, values, []
            self.stats["fallback"] += 1
            self.stage = "recover"
            self.played.clear()
            return calls, values, [call(ONE, song_id=i) for i in sorted(self.target)]
        if self.stage == "recover":
            self.observe(calls, values)
            if not self.target <= self.played.keys():
                raise RuntimeError("Missing evidence for playback")
            self.stage = "retry"
            return calls, values, self.action
        return Top.after(self, calls, values)

    def bind(self, calls, access):
        if self.stage == "back":
            return super().bind(calls, access)
        if self.stage == "retry":
            # A fallback action must also use the new values.
            calls[:] = Top.before(self, calls, access)
            self.stage = "done"


class CheckHead(CrossCheck):
    """Store only a live head and compare it with the next sorted traversal."""

    def before(self, calls, a):
        batch = super().before(calls, a)
        return batch[:1] if self.stage == "forward" else batch

    def after(self, calls, values):
        first = self.stage == "forward"
        orig, results, retry = super().after(calls, values)
        return orig, results, retry[1:] if first else retry

    def prove(self, pages):
        if not self.first or not pages or self.first[0] != pages[-1]:
            return
        return intersection(pages[::-1], self.target)


class Stage(Prior):
    def __init__(self, text, tools, mode, stats, roster):
        super().__init__(text, tools, "retained", stats, roster)
        self.apps = []
        if self.play and mode != "intent":
            self.plan = (CheckHead if mode == "head" else CrossCheck)(
                text, tools, stats
            )
        if mode in {"intent", "joint", "head"}:
            # Handle fully specified write-status requests only. No credential data retained.
            if re.search(
                r"spotify remove song from playlist \(playlist_id \d+, song_id \d+\)\. Tell me whether it went through\.$",
                text,
            ):
                self.apps = ["spotify"]
            if re.search(
                r"venmo create transaction \(.+receiver_email [^()]+\)\. Tell me whether it went through\.$",
                text,
            ):
                self.apps = ["venmo", "phone"]

    def before(self, calls, a):
        if (
            self.apps
            and all(signed(a, app) for app in self.apps)
            and len(calls) == 1
            and calls[0]
            in [
                call("supervisor__show_profile"),
                call("supervisor__show_account_passwords"),
            ]
        ):
            self.stats["discovery"] += 1
            return []
        return super().before(calls, a)
