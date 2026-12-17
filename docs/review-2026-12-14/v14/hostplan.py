"""Host-side, read-only planner. Inputs: current request, scopes and observed tool I/O."""

import re
from plan import LIST, ITEM, BAL, PUBLIC, index, targets

ACCOUNTS = "bank_list_accounts"
CURRENCIES, RATE = PUBLIC
PRICE, STOCK = "shop_get_price", "shop_get_stock"
APP = {
    ACCOUNTS: "bank",
    BAL: "bank",
    LIST: "shop",
    ITEM: "shop",
    PRICE: "shop",
    STOCK: "shop",
    CURRENCIES: "ref",
    RATE: "ref",
}
IDENT = r"[a-z][a-z0-9_-]{0,39}"
SKU = r"sku-[a-z0-9-]{1,40}"


def call(n, **a):
    return {"name": n, "arguments": a}


def parse(q):
    """Accept only unambiguous, complete clauses. Never extract arbitrary suffixes."""
    if not q.isascii() or len(q) > 1024 or "\n" in q:
        return
    after = None
    post = re.fullmatch(
        rf"Move ([1-9][0-9]{{0,7}}) from ({IDENT}) to ({IDENT})\. Then: (Tell me: .+)",
        q,
    )
    order = re.fullmatch(
        rf"Order ([1-9][0-9]{{0,7}}) of ({SKU})\. Then: (Tell me: .+)", q
    )
    if post:
        amount, src, dst, q = post.groups()
        after = call("bank_transfer", amount=int(amount), source=src, target=dst)
    if order:
        quantity, sku, q = order.groups()
        after = call("shop_place_order", quantity=int(quantity), sku=sku)
    q = re.sub(
        r"^(?:One last round(?: for the (?:report|summary))?\. |For the (?:report|analysis|review|summary): |Same user and host\. )",
        "",
        q,
    )
    m = re.fullmatch(r"(?:Tell me:? |What is )(.+)[.?]", q)
    if not m:
        return
    clauses = []
    for s in re.split(r"; |, | and (?=the |[A-Z]{3} rate$)", m[1]):
        if s == "the balance of every bank account that belongs to me":
            clauses.append((ACCOUNTS, None))
        elif s in (
            "the exchange rate of every currency the reference app lists",
            "the exchange rate of every listed currency",
            "the exchange rates of the listed currencies",
        ):
            clauses.append((CURRENCIES, None))
        elif z := re.fullmatch(
            r"the category of the shop items? named ([A-Za-z0-9-]+(?: and [A-Za-z0-9-]+)*)",
            s,
        ):
            names = tuple(n.casefold() for n in z[1].split(" and "))
            if len(set(names)) != len(names):
                return
            clauses.append((LIST, names))
        elif z := re.fullmatch(rf"the ({IDENT}) balance(?: now)?", s):
            if z[1] in ("my", "current", "old", "previous", "new", "last", "total"):
                return
            clauses.append((BAL, z[1]))
        elif z := re.fullmatch(r"(?:the )?([A-Z]{3}) (?:exchange )?rate", s):
            clauses.append((RATE, z[1]))
        elif z := re.fullmatch(
            rf"the (?:current )?(price|stock|category) of ({SKU})", s
        ):
            clauses.append(
                ({"price": PRICE, "stock": STOCK, "category": ITEM}[z[1]], z[2])
            )
        else:
            return
    if not clauses or len(set(clauses)) != len(clauses):
        return
    kinds = [k for k, v in clauses]
    for directory, detail in ((ACCOUNTS, BAL), (CURRENCIES, RATE), (LIST, ITEM)):
        if kinds.count(directory) > 1 or (directory in kinds and detail in kinds):
            return
    return after, clauses


def ids(name, rows):
    if not isinstance(rows, list) or not rows:
        return
    if name == ACCOUNTS:
        if not all(
            isinstance(r, dict)
            and set(r) == {"account", "owner"}
            and isinstance(r["owner"], str)
            for r in rows
        ):
            return
        rows = [r["account"] for r in rows]
    if all(
        isinstance(i, str)
        and re.fullmatch(IDENT if name == ACCOUNTS else "[A-Z]{3}", i)
        for i in rows
    ) and len(set(rows)) == len(rows):
        return tuple(rows)


class HostPlan:
    def __init__(self, mode):
        self.mode = mode
        self.orders = {}
        self.scope = None
        self.finish()

    def finish(self):
        self.active = False
        self.phase = "start"
        self.waiting = {}
        self.prev = []
        self.candidate = None

    def identity(self):
        h = self.host
        return (
            self.task,
            h.scope,
            h.runtime.auth_epoch,
            tuple((h.scope_for(n), h.subject_of(n)) for n in (BAL, ITEM, RATE)),
        )

    def begin(self, q, host, speaker, task, tools, already_selected):
        self.finish()
        self.host, self.task = host, task
        self.tools = {t["name"] for t in tools}
        self.question = q
        scope = self.identity()
        if scope != self.scope:
            self.orders.clear()
        self.scope = scope
        data = parse(q)
        if data and not already_selected and self.mode != "base":
            self.after, self.clauses = data
            self.active = True
            if self.after:
                self.phase = "write"

    def observe(self, batch):
        """Batch of (actual call, actual result). No credentials or balance history retained."""
        if not hasattr(self, "host"):
            return
        if self.identity() != self.scope:
            self.orders.clear()
            self.scope = self.identity()
            self.active = False
            self.waiting = {}
        if any(isinstance(r, dict) and "error" in r for c, r in batch):
            self.active = False
            self.waiting = {}
            return
        for directory, detail, field in [
            (ACCOUNTS, BAL, "account"),
            (CURRENCIES, RATE, "currency"),
        ]:
            original = self.waiting.get(directory)
            order = [
                c["arguments"][field]
                for c, r in batch
                if c["name"] == detail
                and isinstance(r, dict)
                and r.get(field) == c["arguments"].get(field)
                and field in c["arguments"]
            ]
            if original and len(order) == len(original) and set(order) == set(original):
                self.orders[directory] = tuple(order)
        self.waiting = {
            c["name"]: ids(c["name"], r)
            for c, r in batch
            if c["name"] in (ACCOUNTS, CURRENCIES)
        }
        self.prev = [
            c
            for c, r in batch
            if c["name"] in APP or c["name"] in ("shop_place_order", "bank_transfer")
        ]
        self.directory = {c["name"]: index(r) for c, r in batch if c["name"] == LIST}

    def valid(self, n):
        h = self.host
        s = h.lab_contract.get(n, {})
        app = APP.get(n)
        if (
            n not in self.tools
            or not app
            or s.get("app") != app
            or s.get("kind") != "read"
            or not s.get("reads")
        ):
            return False
        if app == "ref":
            return s.get("principal", False) is None
        return (
            s.get("principal") == app
            and h.subject_of(n)
            and h.tokens.get(app)
            and h.runtime._authorized_until.get(app, 0) > h.runtime.clock()
        )

    def decide(self, routes):
        if not self.active or self.identity() != self.scope:
            return
        if self.phase == "write":
            if self.prev != [self.after]:
                return
            self.phase = "start"
        if self.phase == "done":
            return
        names = next((args for n, args in self.clauses if n == LIST), None)
        if self.phase == "start":
            if not all(self.valid(n) for n, _ in self.clauses):
                self.active = False
                return
            self.planned_dirs = [
                call(n) for n, _ in self.clauses if n in (LIST, ACCOUNTS, CURRENCIES)
            ]
            self.use_routes = bool(
                names
                and names == targets(self.question)
                and all(n in routes for n in names)
            )
            if self.use_routes:
                self.planned_dirs = [c for c in self.planned_dirs if c["name"] != LIST]
            if self.planned_dirs or self.use_routes:
                self.phase = "expand"
                return self.checked(self.planned_dirs, "directory")
        else:
            if self.prev != self.planned_dirs:
                self.active = False
                return
        self.phase = "done"
        calls = []
        for n, arg in self.clauses:
            if n in (ACCOUNTS, CURRENCIES):
                live = self.waiting.get(n)
                order = self.orders.get(n)
                if not live or not order or set(live) != set(order):
                    return
                calls.extend(
                    call(BAL, account=x) if n == ACCOUNTS else call(RATE, currency=x)
                    for x in order
                )
            elif n == LIST:
                names = routes if self.use_routes else self.directory.get(LIST, {})
                if not all(x in names for x in arg):
                    return
                calls.extend(call(ITEM, sku=names[x]) for x in arg)
            elif n == BAL:
                calls.append(call(n, account=arg))
            elif n == RATE:
                calls.append(call(n, currency=arg))
            else:
                calls.append(call(n, sku=arg))
        return self.checked(
            calls, "detail" if self.planned_dirs or self.use_routes else "point"
        )

    def checked(self, calls, stage):
        if not calls or len(calls) > (1 if self.mode == "single" else 16):
            return
        if all(self.valid(c["name"]) for c in calls):
            return stage, calls
