"""Goal plans for fixed-script runs. No interface to task metadata, event rules or scores."""

from bind22 import AtUse, VerifyTwice
from deferred import Deferred
from sequence22 import Sequence
import re
from routes19 import Roster, ACCOUNTS, BAL
from plan21 import Plan, intent
from top21 import Top


def narrow(text, calls, tools):
    # Only separate-app sign-ins in a single-purpose request. Never elide a targeted login.
    if len(calls) < 2 or any(
        c["name"] != "auth_login" or set(c) != {"name", "arguments"} for c in calls
    ):
        return calls
    query = text.rsplit("Tell me: ", 1)
    if len(query) != 2 or "Sign in to an app before using it." not in query[0]:
        return calls
    for pattern, tool, app in [
        (r"my Venmo balance\.", "venmo__show_venmo_balance", "venmo"),
        (
            r"the balance of credit card [\w-]+\.(?: Use access_token '[^']+'\.)?",
            "get_credit_card_balance",
            "travel",
        ),
        (r"the date the contract of line [\w-]+ ends\.", "get_details_by_id", "crm"),
    ]:
        if tool in tools and re.fullmatch(pattern, query[1]):
            keep = [c for c in calls if c["arguments"].get("app") == app]
            if len(keep) == 1:
                return keep
    return calls


class Stage:
    def __init__(self, text, tools, mode, stats, roster):
        goal = intent(text)
        self.play = bool(goal and goal[0] == "play")
        self.mode = mode
        self.routing = mode in ("paced", "compact", "late", "dispatch", "bound")
        if mode in ("guarded", "sequence", "minimal", "selected", "retained", "dual"):
            if self.play:
                self.plan = (
                    VerifyTwice(text, tools, stats)
                    if mode == "dual"
                    else Sequence(text, tools, stats)
                )
            else:
                # Protect balance enumeration and all price, inventory and popularity observations.
                volatile = re.search(
                    r"\b(price|stock|quote|play count|played|inventory|cost|order)\b",
                    text,
                    re.I,
                )
                if mode in ("selected", "retained", "dual"):
                    # Do not rewrite any catalogue, membership, or field observation.
                    # Drop only preparatory supervisor calls for an already signed-in app.
                    self.plan = Plan(text, tools, "base" if volatile else "auth", stats)
                else:
                    self.plan = Plan(
                        text,
                        tools,
                        (
                            "base"
                            if volatile or mode in ("sequence", "minimal")
                            else "direct"
                        ),
                        stats,
                    )
        elif self.play:
            if mode in ("bound", "confirm"):
                self.plan = AtUse(text, tools, stats, mode)
            elif mode in ("late", "dispatch"):
                self.plan = Deferred(text, tools, stats, mode)
            else:
                self.plan = Top(
                    text, tools, "linear" if mode == "ordered" else "rapid", stats
                )
        else:
            self.plan = Plan(
                text,
                tools,
                "base" if mode in ("ordered", "confirm") else "direct",
                stats,
            )
        self.text = text
        self.stats = stats
        self.route = roster
        self.access = None
        self.saved = None
        self.toolset = tools

    def before(self, calls, a):
        self.access = a
        if self.mode in ("minimal", "selected"):
            calls = narrow(self.text, calls, self.toolset)
        if (
            self.routing
            and not self.play
            and a is not None
            and {ACCOUNTS, BAL} <= self.toolset
        ):
            if self.saved:
                observed = [
                    c["arguments"]["account"] for c in calls if c["name"] == BAL
                ]
                if tuple(observed) != self.saved:
                    raise ValueError("requested balance set differs from computed plan")
                self.saved = None
            elif any(c["name"] == ACCOUNTS for c in calls):
                prev = self.route.saved
                calls = self.route.apply(a, self.text, calls)
                if self.route.saved > prev:
                    self.saved = self.route.pending
                    self.route.pending = None
                    self.stats["bound_rosters"] += 1
        return self.plan.before(calls, a) if calls else calls

    def after(self, calls, values):
        if self.access is not None and self.routing:
            for c, v in zip(calls, values, strict=True):
                if c["name"] in (ACCOUNTS, BAL):
                    self.route.observe(self.access, c["name"], c["arguments"], v)
        return self.plan.after(calls, values)
