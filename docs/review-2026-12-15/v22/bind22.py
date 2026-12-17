"""Host physical plan with one dependent action. No direct access to the transport."""

from deferred import Deferred
from top21 import ONE, MANY, PLAY, call, intersection
from math import isqrt


class Binding:
    """The Host owns a sequential queue for this one decision, distinct from the proposal.
    Only ordinary public reads and an actual user-requested action may be dispatched.
    """

    def __init__(self, model, work, owner):
        self.model = model
        self.work = work
        self.owner = owner
        self.pages = []
        self.closed = False

    def feed(self, access, name, args, result):
        if self.closed or access is not self.owner:
            return
        index = len(self.pages)
        if name != MANY or self.work[index]["arguments"] is not args:
            return
        self.pages.append(result)
        if len(self.pages) != len(self.work):
            return
        self.closed = True
        pick = (
            self.model.prove(self.pages)
            if isinstance(self.model, VerifyTwice)
            else intersection(self.pages, self.model.target)
        )
        if pick and len(self.work) < 8 and self.model.action:
            op = call(PLAY, song_id=pick)
            self.work.append(op)
            self.model.physical.append(op)
            self.model.bound = pick
            self.model.stats["selected"] += 1
            self.model.action = []


class AtUse(Deferred):
    def __init__(self, text, tools, stats, mode):
        super().__init__(text, tools, stats, mode)
        self.bound = None
        self.physical = []
        self.recheck = mode == "confirm"
        if self.recheck:
            self.mode = "base"
            self.method = "linear"

    def before(self, calls, a):
        if self.recheck and not self.locked:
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
                from top21 import Top

                return Top.before(self, calls, a)
            self.locked = True
            self.action = calls
            self.probe = [call(ONE, song_id=i) for i in sorted(self.target)]
            self.lead = 0
            return [
                call(MANY, page_index=i, page_limit=20, sort_by="-play_count")
                for i in range(min(7, isqrt(len(self.target))))
            ]
        return super().before(calls, a)

    def bind(self, calls, access):
        if (
            self.probe
            and self.action
            and self.action[0]["name"] == PLAY
            and len(calls) < 8
            and all(c["name"] == MANY for c in calls)
        ):
            self.physical = calls
            return Binding(self, list(calls), access)

    def after(self, calls, values):
        if self.bound:
            i, self.bound = self.bound, None
            assert calls[-1] == call(PLAY, song_id=i)
            _, _, retry = super().after(calls[:-1], values[:-1])
            assert not retry and i == self.winner
            return calls, values, []
        return super().after(calls, values)


class VerifyTwice(AtUse):
    """Collect the sorted prefix twice. Fall back on live point reads on any disagreement."""

    def __init__(self, text, tools, stats):
        super().__init__(text, tools, stats, "confirm")
        self.width = 0

    def before(self, calls, a):
        ops = super().before(calls, a)
        if self.probe and ops and all(c["name"] == MANY for c in ops):
            self.width = min(3, len(ops))
            return [
                call(MANY, page_index=i, page_limit=20, sort_by="-play_count")
                for _ in range(2)
                for i in range(self.width)
            ]
        return ops

    def prove(self, pages):
        n = self.width
        if not n or len(pages) != 2 * n or pages[:n] != pages[n:]:
            return None
        return intersection(pages[:n], self.target)

    def after(self, calls, values):
        if self.width:
            n, self.width = self.width, 0
            if self.bound:
                _, _, retry = super().after(
                    calls[:n] + calls[-1:], values[:n] + values[-1:]
                )
                assert not retry
                return calls, values, []
            # Keep the action pending. Force a fresh scan of every member on conflict.
            pending, self.probe = self.probe, None
            self.waiting = pending[8:]
            self.stats["fallback"] += 1
            return calls, values, pending[:8]
        return super().after(calls, values)
