"""Collect required argument IDs; resolve the maximum only when the consumer needs it."""

from top21 import Top, PLAY, ONE, MANY


class Deferred(Top):
    def __init__(self, text, tools, stats, mode):
        super().__init__(text, tools, "rapid", stats)
        self.when = mode
        self.waiting = []
        self.action = []
        self.locked = False

    def before(self, calls, a):
        if self.locked:
            return super().before(calls, a)
        reads = all(
            c["name"] == ONE
            and not c.get("as")
            and set(c["arguments"]) == {"song_id"}
            and c["arguments"]["song_id"] in self.target
            for c in calls
        )
        action = (
            len(calls) == 1
            and calls[0]["name"] == PLAY
            and set(calls[0]["arguments"]) == {"song_id"}
        )
        if (
            reads
            and self.target
            and len(self.match) == 1
            and MANY in self.tools
            and a
            and a.lab_contract.get(MANY, {}).get("principal", True) is None
        ):
            self.waiting += calls
            if (
                self.when != "late"
                or {c["arguments"]["song_id"] for c in self.waiting} != self.target
            ):
                return []
        elif not self.waiting:
            return super().before(calls, a)
        else:
            self.action = calls
        pending, self.waiting = self.waiting, []
        self.locked = True
        if (
            not reads
            and not action
            or {c["arguments"]["song_id"] for c in pending} != self.target
        ):
            self.method = "linear"
            self.waiting = pending[8:]
            return pending[:8]
        result = super().before(pending, a)
        if self.probe is None:
            self.method = "linear"
        if len(result) > 8:
            self.waiting = result[8:]
        return result[:8]

    def after(self, calls, values):
        orig, results, retry = super().after(calls, values)
        if self.locked:
            queue = retry + self.waiting
            self.waiting = queue[8:]
            if queue:
                return orig, results, queue[:8]
            action, self.action = self.action, []
            return orig, results, action
        return orig, results, retry
