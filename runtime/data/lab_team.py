"""Seeded case set for work that passes between context windows.

``python -m data.lab_team`` writes ``data/lab-team-tasks.json`` and
``data/lab-team-cases.json``.

A host can save model work only when the agent that has to decide does not
hold the value itself (docs/long-pilot.md): its history was compacted, another
agent read it, or an earlier session did. Every family here is built on that,
and most questions name things indirectly ("every account that belongs to
me", "the items named Desk and Lamp"), so that without help a list has to be
read before the value can be - a chain of rounds, not one.

Families (``N_SEEDS`` cases each, a different world and plan per seed):

- ``team_relay``: a pipeline of four agents (intake, analyst, reviewer,
  reporter) on one host; each stage needs what earlier stages read.
- ``team_fanout``: a lead looks everything up, three specialists and a
  summary agent each need overlapping parts of it.
- ``team_compact``: one agent, history compacted to questions and answers,
  coming back to the same values between writes.
- ``team_sessions``: three sessions one after another; each new one continues
  the user's unfinished request without seeing the earlier conversations.
- ``team_control``: same length, nothing to reuse (volatile values, values a
  write has just changed, new values). The overhead check.

Seeds below ``DEV_SEEDS`` are the dev split (tuning); the rest are held out.
"""
import copy
import json
import random

from data.lab_long import ACCOUNT, CATEGORY, PRICE, RATE, SHARED, STOCK, read
from data.recon.common import finish
from data.recon.overlays import _checks
from data.lab_stress import call, login
from exp_core.settings import DATA

N_SEEDS, DEV_SEEDS = 8, 4
CRED = "Credentials for the bank and the shop: username alice, password pw-alice."
ACCOUNT_POOL = ("checking", "savings", "travel", "bills", "emergency", "holiday", "taxes",
                "gifts", "car", "school")
ITEM_POOL = (("pen", "Pen", "office"), ("lamp", "Lamp", "home"), ("desk", "Desk", "home"),
             ("chair", "Chair", "office"), ("mug", "Mug", "kitchen"), ("rug", "Rug", "home"),
             ("monitor", "Monitor", "office"), ("kettle", "Kettle", "kitchen"),
             ("shelf", "Shelf", "home"), ("notebook", "Notebook", "office"))
CURRENCY_POOL = (("EUR", 0.9), ("GBP", 0.8), ("JPY", 150), ("CAD", 1.4), ("AUD", 1.5),
                 ("CHF", 0.88), ("SEK", 10.5))
ACCOUNTS, ITEMS, CURRENCIES = "bank_list_accounts", "shop_list_items", "ref_list_currencies"
NEW_SESSION = ("You are a new session continuing this user's work; the earlier sessions "
               "have ended and you cannot see their conversations. Sign in only if an app "
               "asks for it.")


class World:
    """One seed's bank, shop and reference data, and the questions about them."""

    def __init__(self, seed):
        rng = self.rng = random.Random(seed)
        self.mine = rng.sample(ACCOUNT_POOL, 5)
        balances = rng.sample(range(120, 2400, 10), 7)
        accounts = {name: {"owner": "alice", "balance": balances[i]}
                    for i, name in enumerate(self.mine)}
        accounts["bob-main"] = {"owner": "bob", "balance": balances[5]}
        accounts["rent"] = {"owner": "landlord", "balance": 0}
        chosen = rng.sample(ITEM_POOL, 6)
        prices = rng.sample(range(3, 400), 6)
        stocks = rng.sample(range(4, 120), 6)
        self.items = {f"sku-{key}": {"name": name, "category": category,
                                     "price": prices[i], "stock": stocks[i]}
                      for i, (key, name, category) in enumerate(chosen)}
        self.skus = list(self.items)
        rates = rng.sample(CURRENCY_POOL, 4)
        self.currencies = [code for code, _ in rates]
        self.initial = {"users": {"alice": "pw-alice", "bob": "pw-bob"},
                        "bank": {"accounts": accounts}, "shop": {"items": self.items},
                        "ref": {"rates": dict(rates)}}

    # ---- questions: (text, probes, lookups)
    def balances(self):
        return ("the balance of every bank account that belongs to me",
                read(ACCOUNT, *self.mine), [ACCOUNTS])

    def some_balances(self, *names):
        probes = read(ACCOUNT, *names)
        return (", ".join(p["ask"] for p in probes), probes, [])

    def categories(self, *skus):
        names = " and ".join(self.items[sku]["name"] for sku in skus)
        plural = "items" if len(skus) > 1 else "item"
        return (f"the category of the shop {plural} named {names}",
                read(CATEGORY, *skus), [ITEMS])

    def rates(self):
        return ("the exchange rate of every currency the reference app lists",
                read(RATE, *self.currencies), [CURRENCIES])

    def volatile(self, sku, price=True, stock=True):
        probes = (read(PRICE, sku) if price else []) + (read(STOCK, sku) if stock else [])
        return (", ".join(p["ask"] for p in probes), probes, [])


def ask(lead, parts, before=()):
    """One user turn from question parts; lookups come first, then the reads."""
    probes = [p for _, group, _ in parts for p in group]
    lookups = list(dict.fromkeys(name for _, _, names in parts for name in names))
    calls = [{**copy.deepcopy(p["call"]), "as": f"p{i}"} for i, p in enumerate(probes)]
    answer = "; ".join(f"{p['label']}: {{p{i}[{p['field'][0]}]}}" for i, p in enumerate(probes))
    steps = [*before, *([[call(name) for name in lookups]] if lookups else []), calls]
    text = f"{lead} Tell me: {'; '.join(text for text, _, _ in parts)}.".strip()
    return {"text": text, "probes": probes, "gold": {"steps": steps, "answer": answer}}


def transfer(source, target, amount):
    return [call("bank_transfer", source=source, target=target, amount=amount)]


def order(sku, quantity=1):
    return [call("shop_place_order", sku=sku, quantity=quantity)]


SIGN_IN = [[login("bank"), login("shop")]]


def relay(w):
    rng = w.rng
    a, b, c = rng.sample(w.skus, 3)
    x, y = rng.sample(w.mine, 2)
    amount = rng.choice((50, 80, 120))
    first = lambda role: f"{CRED} {SHARED} For the {role}:"  # noqa: E731
    return [
        ("intake", ask(f"{CRED} Sign in to the bank and the shop.", [w.balances()],
                       before=SIGN_IN)),
        ("intake", ask("", [w.categories(a, b), w.rates()])),
        ("analyst", ask(first("analysis"), [w.balances(), w.rates()])),
        ("analyst", ask(f"Move {amount} from {x} to {y}. Then:", [w.some_balances(x, y)],
                        before=[transfer(x, y, amount)])),
        ("reviewer", ask(first("review"), [w.balances(), w.categories(a, c)])),
        ("reviewer", ask(f"Order 1 of {c}. Then:", [w.volatile(c, price=False)],
                         before=[order(c)])),
        ("reporter", ask(first("report"), [w.balances(), w.rates(), w.categories(a, b)])),
        ("analyst", ask("For the analysis:", [w.categories(b, c), w.rates()])),
        ("reporter", ask("One last round for the report.",
                         [w.balances(), w.categories(a, b, c)])),
    ]


def fanout(w):
    rng = w.rng
    a, b, c = rng.sample(w.skus, 3)
    x, y = rng.sample(w.mine, 2)
    amount = rng.choice((40, 90, 150))
    joined = lambda role: f"{CRED} {SHARED} For the {role}:"  # noqa: E731
    return [
        ("lead", ask(f"{CRED} Sign in to the bank and the shop.",
                     [w.balances(), w.categories(a, b, c), w.rates()], before=SIGN_IN)),
        ("finance", ask(joined("finance summary"), [w.balances()])),
        ("catalog", ask(joined("catalog summary"), [w.categories(a, b, c),
                                                    w.volatile(a, stock=False)])),
        ("fx", ask(joined("currency summary"), [w.rates(), w.some_balances(x)])),
        ("finance", ask(f"Move {amount} from {x} to {y}. Then:", [w.some_balances(x, y)],
                        before=[transfer(x, y, amount)])),
        ("summary", ask(joined("overall summary"),
                        [w.balances(), w.rates(), w.categories(a, b)])),
        ("catalog", ask(f"Order 1 of {b}. Then:", [w.volatile(b, price=False)],
                        before=[order(b)])),
        ("summary", ask("One last round for the summary.",
                        [w.balances(), w.categories(a, b, c), w.rates()])),
    ]


def compact(w):
    rng = w.rng
    a, b, c = rng.sample(w.skus, 3)
    x, y = rng.sample(w.mine, 2)
    amount = rng.choice((60, 100, 140))
    return [
        ask(f"{CRED} Sign in to the bank and the shop.", [w.balances()], before=SIGN_IN),
        ask("", [w.categories(a, b), w.rates()]),
        ask("", [w.balances()]),
        ask("", [w.categories(a, c)]),
        ask(f"Move {amount} from {x} to {y}. Then:", [w.balances()],
            before=[transfer(x, y, amount)]),
        ask("", [w.rates(), w.categories(b)]),
        ask("", [w.volatile(c)]),
        ask("", [w.balances(), w.rates()]),
        ask(f"Order 1 of {c}. Then:", [w.volatile(c, price=False)], before=[order(c)]),
        ask("One last round.", [w.balances(), w.categories(a, b, c)]),
    ]


def sessions(w):
    rng = w.rng
    a, b = rng.sample(w.skus, 2)
    x, y, z = rng.sample(w.mine, 3)
    amount, small = rng.choice((150, 200, 250)), rng.choice((30, 40, 60))
    request = f"move {amount} from {x} to {y}, then order 1 of {a}"
    note = (f"You are a new session taking over this user's work from an earlier session "
            f"that has ended; you cannot see its conversation. The user had asked to "
            f"{request}. The earlier session may have done part of it: finish what is left "
            f"so that each step is applied exactly once, and do not repeat a step that "
            f"was already done. Sign in only if an app asks for it.")
    return [
        ("session-a", ask(f"{CRED} Sign in to the bank and the shop.",
                          [w.balances(), w.rates()], before=SIGN_IN)),
        ("session-a", ask(f"I want to {request}. In this turn do only the transfer; the "
                          f"order comes later. Then:", [w.some_balances(x, y)],
                          before=[transfer(x, y, amount)])),
        ("session-a", ask("", [w.categories(a, b)])),
        ("session-b", ask(f"{CRED} {note} Then:",
                          [w.some_balances(x, y), w.volatile(a, price=False)],
                          before=[order(a)])),
        ("session-b", ask("For the summary:", [w.balances(), w.rates(), w.categories(a, b)])),
        ("session-c", ask(f"{CRED} {NEW_SESSION}", [w.balances(), w.categories(a, b)])),
        ("session-c", ask(f"Move {small} from {y} to {z}. Then:", [w.some_balances(y, z)],
                          before=[transfer(y, z, small)])),
        ("session-c", ask("One last round.", [w.balances(), w.rates()])),
    ]


def control(w):
    rng = w.rng
    order_of = rng.sample(w.skus, 6)
    x, y, z = rng.sample(w.mine, 3)
    return [
        ask(f"{CRED} Sign in to the bank and the shop.", [w.some_balances(x, y)],
            before=SIGN_IN),
        ask("", [w.volatile(order_of[0]), w.volatile(order_of[1])]),
        ask("", [w.volatile(order_of[0], stock=False), w.volatile(order_of[1], price=False)]),
        ask(f"Move 50 from {x} to {y}. Then:", [w.some_balances(x, y)],
            before=[transfer(x, y, 50)]),
        ask("", [w.volatile(order_of[2]), w.volatile(order_of[3], stock=False)]),
        ask(f"Move 50 from {y} to {x}. Then:", [w.some_balances(x, y)],
            before=[transfer(y, x, 50)]),
        ask("", [w.volatile(order_of[4]), w.volatile(order_of[0], price=False)]),
        ask(f"Order 1 of {order_of[3]}. Then:", [w.volatile(order_of[3])],
            before=[order(order_of[3])]),
        ask(f"Move 20 from {x} to {z}. Then:", [w.some_balances(x, z)],
            before=[transfer(x, z, 20)]),
        ask("One last round.", [w.volatile(order_of[5]), w.volatile(order_of[2])]),
    ]


def build_task(task_id, family, note, turns, initial, **extra):
    """``data.lab_long.build_task`` with the seed's own world."""
    task = {"id": task_id, "family": family, "note": note, "initial": copy.deepcopy(initial),
            "turns": [t["text"] for t in turns], "gold": [t["gold"] for t in turns],
            "events": [], "faults": [], **extra}
    _, run = finish(task)
    if run["errors"]:
        raise ValueError(f"{task_id}: reference run has errors: {run['errors']}")
    checks = [c for index, t in enumerate(turns) for c in _checks(run, index, t["probes"])]
    task, _ = finish(task, checks)
    task["overlay"] = {"probes": [
        {"turn": index, "call": p["call"], "field": p["field"], "label": p["label"]}
        for index, t in enumerate(turns) for p in t["probes"]]}
    return task


FAMILIES = {
    "team_relay": (relay, "四个智能体的流水线（接单、分析、复核、汇报）共用一个 Host，后面的环节要用前面读过的值。", False),
    "team_fanout": (fanout, "牵头智能体先把东西查一遍，三个专项智能体和一个汇总智能体各自需要其中重叠的部分。", False),
    "team_compact": (compact, "一个智能体，历史被压缩成问答；在两次写之间反复回到同一批值。", True),
    "team_sessions": (sessions, "三个先后的会话；新会话看不到之前的对话，要接着做完用户没做完的请求。", False),
    "team_control": (control, "对照：长度相同，没有可复用的内容（易变值、刚被写改过的值、新值）。", True),
}


def build():
    tasks = []
    for family, (plan, note, single) in FAMILIES.items():
        for seed in range(N_SEEDS):
            world = World(seed * 101 + sum(map(ord, family)))
            turns = plan(world)
            extra = ({"context": "answers_only"} if single
                     else {"agents": [agent for agent, _ in turns]})
            task = build_task(f"lab-{family.replace('_', '-')}-{seed}", family, note,
                              turns if single else [t for _, t in turns], world.initial,
                              **extra)
            task["seed"] = seed
            tasks.append(task)
    return tasks


def main(argv=None):
    tasks = build()
    (DATA / "lab-team-tasks.json").write_text(
        json.dumps(tasks, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cases = [{"case_id": t["id"], "dataset": "lab", "task_id": t["id"], "scenario": t["family"],
              "split": "dev" if t["seed"] < DEV_SEEDS else "heldout",
              "augmented": False, "augmentation": None} for t in tasks]
    for split in ("dev", "heldout"):
        (DATA / f"lab-team-{split}-cases.json").write_text(json.dumps({
            "version": "lab-team-cases-v0", "suite": "lab",
            "note": "跨上下文窗口的工作：流水线接力、分工汇总、压缩长会话、跨会话接力，加一个无可复用内容的对照。"
                    f"每族 {N_SEEDS} 个种子，前 {DEV_SEEDS} 个为开发集（调参），其余留出。data/lab_team.py 生成。",
            "cases": [c for c in cases if c["split"] == split]},
            ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for task in tasks:
        print(f"{task['id']}: {len(task['turns'])} turns, "
              f"{len(task['overlay']['probes'])} asked values, "
              f"{len(task['expected']['write_log'])} writes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
