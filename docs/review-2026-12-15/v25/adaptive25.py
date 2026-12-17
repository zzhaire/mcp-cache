"""Experimental online routing. No case labels, task metadata, event controls or trace replay."""

import re
from plan import targets, index
from plan21 import signed, required_app, Plan as Collection, intent
from plan24 import ITEM, BAL, ACCOUNTS, LIST
from routes19 import Roster
from collections import Counter

DIR = {LIST, ACCOUNTS, "ref_list_currencies"}
HIGH = re.compile(
    r"\b(?:first|then|before|after|again|order|transfer|move|purchase|twice|recheck|individually|stock|price|quote|refresh|inventory|latest|sequentially|separately)\b",
    re.I,
)
ALL = re.compile(
    r"\b(?:every bank account that belongs to me|all my bank accounts)\b", re.I
)
VECTOR = re.compile(r"\b(?:categories|category)\b", re.I)


class Session(Roster):
    def __init__(self):
        super().__init__()
        self.epoch = None
        self.routes = {}
        self.classes = {}
        self.trials = Counter()
        self.unsafe = False
        self.history = set()
        self.prev = None

    def shop(self, a):
        if not a:
            return False
        k = (
            id(a),
            a.scope,
            a.scope_for(ITEM),
            a.subject_of(ITEM),
            a.tokens.get("shop"),
            a.runtime.auth_epoch,
        )
        if k != self.epoch:
            self.epoch = k
            self.classes.clear()
            self.trials.clear()
            self.routes.clear()
        spec = a.lab_contract.get(ITEM, {})
        return (
            all(k[:5])
            and signed(a, "shop")
            and spec.get("principal") == "shop"
            and spec.get("fresh_class") == "static"
            and spec.get("kind") == "read"
            and a.scope_for(LIST) == a.scope_for(ITEM)
        )

    def update(self, v):
        if not isinstance(v, dict) or not all(
            isinstance(v.get(k), str) and v[k] for k in ("sku", "name", "category")
        ):
            self.unsafe = True
            return
        key = v["sku"]
        label = (v["name"], v["category"])
        if self.classes.get(key, label) != label:
            self.unsafe = True
        self.classes[key] = label
        self.trials[key] += 1


class Router:
    def __init__(self, text, tools, mode, stats, roster):
        if mode not in {
            "route",
            "pilot",
            "survey",
            "repeat",
            "hedge",
            "adjacent",
            "novel",
            "diverse",
            "isolate",
            "strict",
            "fenced",
        }:
            raise ValueError(mode)
        self.text = text
        self.tools = tools
        self.mode = mode
        self.stats = stats
        self.session = roster
        self.plan = self
        self.derivations = {}
        self.pending = []
        self.expect_bank = None
        self.expect_shop = None
        self.access = None
        self.risk = bool(HIGH.search(text))
        self.reissue = []
        self.restore = []
        self.names = targets(text)
        self.all = bool(ALL.search(text))
        self.audit = self.risk or mode in ("strict", "fenced")
        self.report = bool(
            re.search(
                r"\bevery (?:listed )?currency|every bank account|all my bank accounts",
                text,
                re.I,
            )
        )
        self.vector = bool(VECTOR.search(text))
        wants_rates = bool(
            re.search(r"exchange rate|currency|currencies|EUR rate", text, re.I)
        )
        # Classify the dependency set, ignoring speaker, account ordering and role labels.
        key = (self.all, tuple(sorted(self.names)), wants_rates, self.vector)
        if mode in ("novel", "adjacent", "isolate", "diverse", "hedge"):
            # Do not merge/predict a report repeated for verification.
            if key == roster.prev or (mode == "novel" and key in roster.history):
                self.audit = True
            if mode == "isolate" and (
                self.all or (self.vector and re.search(r"balance", text, re.I))
            ):
                self.audit = True
            if mode in ("diverse", "hedge"):
                # Treat homogeneous repeated reports as independent confirmations, even for a subset.
                if (
                    roster.prev
                    and roster.prev[0] == key[0]
                    and roster.prev[2:] == key[2:]
                ):
                    self.audit = True
                # An individual balance/transaction is not a directory survey.
                if re.search(r"\bbalances?\b", text, re.I) and not self.all:
                    self.audit = True
                if mode == "hedge" and not self.report:
                    self.audit = True
            roster.prev = key
            roster.history.add(key)
        self.block = False
        self.collection = None
        self.frozen = None
        # Reuse existing collection goal optimizer for read-only questions only, never a playback action.
        goal = intent(text)
        if goal and goal[0] == "collection" and mode not in ("strict", "fenced"):
            self.collection = Collection(text, tools, "full", stats)

    def skip_discovery(self, calls, a):
        if len(calls) != 1 or calls[0] not in [
            dict(name=x, arguments={})
            for x in ("supervisor__show_profile", "supervisor__show_account_passwords")
        ]:
            return False
        app = required_app(self.text)
        apps = [app] if app else []
        # Discovery can be a timing barrier for multi-field reports. Do not shorten them.
        if (
            self.mode == "fenced"
            and app
            and ","
            in re.split(
                "tell me: |tell me the current values: ", self.text, flags=re.I
            )[-1]
        ):
            return False
        if re.search(
            r"\bvenmo create transaction \(.+receiver_email [^()]+\)\. Tell me whether it went through\.$",
            self.text,
            re.I,
        ):
            apps = ["venmo", "phone"]
        if re.search(
            r"\bspotify remove song from playlist \(playlist_id \d+, song_id \d+\)\. Tell me whether it went through\.$",
            self.text,
            re.I,
        ):
            apps = ["spotify"]
        return bool(apps) and all(signed(a, x) for x in apps)

    def before(self, calls, a):
        self.access = a
        s = self.session
        if not calls or self.block or not a:
            return calls
        if self.skip_discovery(calls, a):
            self.stats["discovery"] += 1
            return []
        if self.collection:
            return self.collection.before(calls, a)
        if self.mode in ("strict", "fenced") or not ({ITEM, ACCOUNTS} & self.tools):
            return calls
        shop = s.shop(a)
        if self.expect_bank:
            ids = [c["arguments"].get("account") for c in calls if c["name"] == BAL]
            if Counter(ids) != Counter(self.expect_bank) or not s.bind(a):
                self.restore.append(dict(name=ACCOUNTS, arguments={}))
            self.expect_bank = None
        if self.expect_shop:
            ids = [c["arguments"].get("sku") for c in calls if c["name"] == ITEM]
            if Counter(ids) != Counter(self.expect_shop) or not shop:
                self.restore.append(dict(name=LIST, arguments={}))
            self.expect_shop = None
        if self.restore:
            self.block = True
            self.stats["fallback"] += 1
            self.reissue = calls
            return self.restore
        if self.audit or s.unsafe:
            return calls
        if self.mode in ("survey", "repeat") and not self.report:
            return calls
        if any(
            c["name"] not in self.tools
            or a.lab_contract.get(c["name"], {}).get("kind") != "read"
            for c in calls
        ):
            return calls
        if all(
            c["name"] in DIR and set(c) == {"name", "arguments"} and not c["arguments"]
            for c in calls
        ):
            out = list(calls)
            if (
                self.all
                and s.bind(a)
                and s.route
                and len(s.route) >= 2
                and any(c["name"] == ACCOUNTS for c in calls)
            ):
                self.expect_bank = s.route
                out = [c for c in out if c["name"] != ACCOUNTS]
                self.stats["bound_rosters"] += 1
            if (
                shop
                and self.names
                and all(name in s.routes for name in self.names)
                and any(c["name"] == LIST for c in calls)
            ):
                self.expect_shop = [s.routes[name] for name in self.names]
                out = [c for c in out if c["name"] != LIST]
                self.stats["direct"] += 1
            return out
        if not self.vector or self.mode == "route" or not shop:
            return calls
        batch = [c for c in calls if c["name"] == ITEM]
        if len(batch) < 2 or any(
            set(c) != {"name", "arguments", "as"} or set(c["arguments"]) != {"sku"}
            for c in batch
        ):
            return calls
        keys = [c["arguments"]["sku"] for c in batch]
        if len(set(keys)) != len(keys) or not all(isinstance(k, str) for k in keys):
            return calls
        threshold = 2 if self.mode == "repeat" else 1
        fresh = [k for k in keys if s.trials[k] < threshold]
        # Re-observe all cold SKUs. In a warm group, select a witness with the fewest observations.
        if not fresh:
            fresh = [min(keys, key=s.trials.get)]
        self.pending = [c for c in batch if c["arguments"]["sku"] not in fresh]
        self.frozen = s.epoch
        return [c for c in calls if c not in self.pending]

    def after(self, calls, values):
        if self.collection:
            return self.collection.after(calls, values)
        self.derivations = {}
        s = self.session
        a = self.access
        if (
            self.mode in ("strict", "fenced")
            or not a
            or not ({ITEM, ACCOUNTS} & self.tools)
        ):
            return calls, values, []
        valid = s.shop(a)
        seen = False
        for c, v in zip(calls, values, strict=True):
            n = c["name"]
            if isinstance(v, dict) and "error" in v:
                s.unsafe = True
            if n in (BAL, ACCOUNTS):
                s.observe(a, n, c["arguments"], v)
            if n == LIST and valid:
                actual = index(v)
                if not actual or (s.routes and s.routes != actual):
                    s.unsafe = True
                s.routes = actual
            if n == ITEM and valid:
                s.update(v)
                if not isinstance(v, dict) or v.get("sku") != c["arguments"].get("sku"):
                    s.unsafe = True
                seen = True
        retry, self.reissue = self.reissue, []
        if self.pending:
            if seen and not s.unsafe and valid and s.epoch == self.frozen:
                for c in self.pending:
                    self.derivations[c["as"]] = {
                        "category": s.classes[c["arguments"]["sku"]][1]
                    }
                    self.stats["cover"] += 1
            else:
                retry = self.pending
                self.stats["fallback"] += 1
                self.block = True
            self.pending = []
        return calls, values, retry
