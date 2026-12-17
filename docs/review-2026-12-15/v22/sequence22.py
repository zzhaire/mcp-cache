"""Delay a complete, unaliased argmax input until the requested action.
Keep the original page reads and every member read, in order."""

from top21 import Top, ONE, PLAY


class Sequence(Top):
    def __init__(self, text, tools, stats):
        super().__init__(text, tools, "linear", stats)
        self.collected = []
        self.physical = None
        self.follow = []
        self.disabled = False
        self.issued = False

    def before(self, calls, a):
        if self.disabled:
            return super().before(calls, a)
        if len(self.match) != 1 or not self.target:
            return super().before(calls, a)
        if all(
            c["name"] == ONE
            and not set(c) - {"name", "arguments"}
            and set(c["arguments"]) == {"song_id"}
            and c["arguments"]["song_id"] in self.target
            for c in calls
        ):
            self.collected.extend(calls)
            return []
        if self.collected:
            held, self.collected = self.collected, []
            self.disabled = True
            self.follow = calls
            ids = [c["arguments"]["song_id"] for c in held]
            if (
                len(calls) == 1
                and calls[0]["name"] == PLAY
                and set(calls[0]["arguments"]) == {"song_id"}
                and len(ids) == len(self.target)
                and set(ids) == self.target
            ):
                self.physical = held
            return held
        if any(c["name"] == ONE for c in calls):
            self.disabled = True
        return super().before(calls, a)

    def bind(self, calls, access):
        if calls is self.physical:
            return SequentialBatch(self, access, list(calls))

    def after(self, calls, values):
        if self.issued:
            assert calls[-1]["name"] == PLAY and len(values) == len(calls)
            self.issued = False
        orig, results, retry = super().after(calls, values)
        retry += self.follow
        self.follow = []
        self.physical = None
        return orig, results, retry


class SequentialBatch:
    def __init__(self, model, owner, work):
        self.model = model
        self.owner = owner
        self.work = work
        self.seen = 0
        self.closed = False

    def feed(self, access, name, args, result):
        if (
            self.closed
            or access is not self.owner
            or name != ONE
            or self.work[self.seen]["arguments"] is not args
        ):
            return
        self.seen += 1
        if (
            not isinstance(result, dict)
            or result.get("song_id") != args["song_id"]
            or type(result.get("play_count")) != int
            or result["play_count"] < 0
        ):
            self.closed = True
            return
        self.model.observe([self.work[self.seen - 1]], [result])
        if self.seen == len(self.work):
            self.closed = True
            op = Top.before(self.model, self.model.follow, access)
            self.work.extend(op)
            self.model.physical.extend(op)
            self.model.follow = []
            self.model.issued = True
