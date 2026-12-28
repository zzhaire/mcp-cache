"""Rebuild the selected BFCL multi-turn tasks on the lab server layer.

``./run recon-build bfcl`` writes ``data/recon-bfcl-tasks.json`` and
``data/recon-bfcl-cases.json``. Each original task keeps its backend state,
user turns and reference calls; ``data.recon.overlays`` adds the scenarios.
"""
import ast
import json
import re

from data.recon.common import PASSWORD, USER, login_step
from data.recon.overlays import overlays
from exp_core.lab.domains.bfcl import APPS, PUBLIC_APPS, BfclDomain
from exp_core.settings import DATA

CREDENTIALS = (f"Credentials for every app: username {USER}, password {PASSWORD}. "
               "Sign in to an app before using it. ")
# Writes a second application of which changes the outcome.
NON_IDEMPOTENT = {"book_flight", "purchase_insurance", "place_order", "fund_account",
                  "withdraw_funds", "send_message", "create_ticket", "fillFuelTank"}


KEYED = {"book_flight", "purchase_insurance", "place_order", "fund_account", "withdraw_funds"}
# The read that shows whether an unkeyed write was applied.
VERIFY = {"send_message": {"name": "view_messages_sent", "arguments": {}},
          "create_ticket": {"name": "get_user_tickets", "arguments": {}},
          "fillFuelTank": {"name": "displayCarStatus", "arguments": {"option": "fuel"}}}


def parse(text):
    node = ast.parse(text, mode="eval").body
    return {"name": node.func.id,
            "arguments": {k.arg: ast.literal_eval(k.value) for k in node.keywords}}


_DATE = re.compile(r"\b(January|February|March|April|May|June|July|August|September|"
                   r"October|November|December) (\d{1,2}), (\d{4})\b")


def _prompt_dates(text, prompt):
    """``text`` with each written-out date the prompt states in another year
    put in the prompt's year.

    Upstream BFCL v4 moved the dates of its questions forward but not every
    copy of them inside the ground truth: multi_turn_base_176 asks for a ticket
    about "December 15, 2026" while its reference ticket says "December 15,
    2023". A model that copies the prompt then fails the reference. Only a
    date whose month and day the prompt states, in exactly one other year, is
    changed (2026-12-12).
    """
    def fix(match):
        month, day, year = match.groups()
        years = set(re.findall(rf"\b{month} {day}, (\d{{4}})\b", prompt))
        return f"{month} {day}, {years.pop()}" if len(years) == 1 and year not in years \
            else match[0]
    return _DATE.sub(fix, text)


def base_task(entry, truth):
    apps = {APPS[c] for c in entry["involved_classes"]} - PUBLIC_APPS
    turns = [" ".join(m["content"] for m in turn) for turn in entry["question"]]
    prompt = " ".join(turns)
    gold = []
    for index, calls in enumerate(truth):
        steps = [[parse(_prompt_dates(call, prompt))] for call in calls]
        if index == 0:
            steps.insert(0, login_step(apps))
        gold.append({"steps": steps, "answer": "done"})
    turns[0] = CREDENTIALS + turns[0]
    return {"id": "recon-bfcl-" + entry["id"].rsplit("_", 1)[-1], "domain": "bfcl",
            "source": {"dataset": "bfcl", "task_id": entry["id"]},
            "involved_classes": entry["involved_classes"],
            "excluded_function": entry.get("excluded_function", []),
            "initial": entry["initial_config"], "users": {USER: PASSWORD},
            "turns": turns, "gold": gold}


def _argument(gold, name):
    for turn in gold:
        for step in turn["steps"]:
            for call in step:
                if name in call["arguments"]:
                    return call["arguments"][name]
    return None


def probes(task):
    """Reads of this task's own state whose value a user could ask for."""
    domain = BfclDomain({**task})
    out = []

    def probe(name, arguments, field, label, ask, fresh, app, event=None):
        if name in domain.tools:
            out.append({"call": {"name": name, "arguments": arguments}, "field": field,
                        "label": label, "ask": ask, "fresh": fresh, "app": app,
                        "event": event})

    trading = domain.instances.get("TradingBot")
    if trading:
        symbol = _argument(task["gold"], "symbol") or sorted(trading.stocks)[0]
        if symbol in trading.stocks:
            probe("get_stock_info", {"symbol": symbol}, ["price"], symbol,
                  f"the current price of {symbol}", "volatile", "trading",
                  {"kind": "add", "target": "TradingBot", "path": ["stocks", symbol, "price"],
                   "value": 7.5})
        probe("get_account_info", {}, ["balance"], "balance",
              "my trading account balance", "slow", "trading",
              {"kind": "add", "target": "TradingBot", "path": ["account_info", "balance"],
               "value": 500})
    travel = domain.instances.get("TravelAPI")
    if travel:
        token = _argument(task["gold"], "access_token") or travel.access_token
        card = _argument(task["gold"], "card_id") or next(iter(travel.credit_card_list), None)
        if token and card in travel.credit_card_list:
            probe("get_credit_card_balance", {"access_token": token, "card_id": card},
                  ["card_balance"], card, f"the balance of credit card {card}", "slow",
                  "travel", {"kind": "add", "target": "TravelAPI",
                             "path": ["credit_card_list", card, "balance"], "value": -120})
    ticket = domain.instances.get("TicketAPI")
    if ticket:
        known = [t for t in ticket.ticket_queue if isinstance(t.get("id"), int)
                 and isinstance(t.get("priority"), int)]
        if known:
            index = ticket.ticket_queue.index(known[0])
            number, priority = known[0]["id"], known[0]["priority"]
            probe("get_ticket", {"ticket_id": number}, ["priority"], "priority",
                  f"the priority of ticket {number}", "slow", "ticket",
                  {"kind": "set", "target": "TicketAPI",
                   "path": ["ticket_queue", index, "priority"],
                   "value": 4 if priority == 5 else 5})
    vehicle = domain.instances.get("VehicleControlAPI")
    if vehicle:
        probe("displayCarStatus", {"option": "fuel"}, ["fuelLevel"], "fuel",
              "the fuel level of the car", "volatile", "vehicle",
              {"kind": "add", "target": "VehicleControlAPI", "path": ["fuelLevel"],
               "value": 2.5 if vehicle.fuelLevel < 40 else -2.5})
        probe("check_tire_pressure", {}, ["frontLeftTirePressure"], "tire",
              "the front left tire pressure", "volatile", "vehicle")
    message = domain.instances.get("MessageAPI")
    if message:
        probe("get_message_stats", {}, ["stats", "total_contacts"], "contacts",
              "how many contacts I have messaged", "slow", "message")
    if domain.instances.get("GorillaFileSystem"):
        probe("pwd", {}, ["current_working_directory"], "directory",
              "the current working directory", "slow", "fs")
    return out


def write_calls(task):
    domain = BfclDomain({**task})
    return [(t, s, call["name"]) for t, turn in enumerate(task["gold"])
            for s, step in enumerate(turn["steps"]) for call in step
            if domain.tools.get(call["name"], {}).get("kind") == "write"]


CURRENCIES = ("EUR", "GBP", "JPY", "CAD", "INR")
DESTINATIONS = ("LAX", "ORD", "BOS", "SFO", "JFK", "CDG", "LHR", "HND")


def groups(task):
    """Values asked for in groups, for the team families.

    BFCL's backends are small, so a group is either a list and its items
    (every user of the messaging app; every order in the trading account) or
    a set of values the user names together (fares to several airports,
    exchange rates for several currencies). Later agents ask for overlapping
    groups, so what earlier agents read can be handed over. No write: the
    benchmark's writes are its own task's.
    """
    domain = BfclDomain({**task})
    out = []

    def works(name, arguments):
        try:
            domain.call(name, arguments, shadow=True)
            return True
        except Exception:  # noqa: BLE001
            return False

    try:
        if domain.instances.get("TravelAPI"):
            home = _argument(task["gold"], "travel_from") or "JFK"
            date = _argument(task["gold"], "travel_date") or "2024-12-15"
            airports = (domain.call("list_all_airports", {}, shadow=True)
                        if "list_all_airports" in domain.tools else []) or []
            # The routes the backend has from the home airport, in a fixed order.
            to = [a for a in [*DESTINATIONS, *airports] if a != home and works(
                "get_flight_cost", {"travel_from": home, "travel_to": a,
                                    "travel_date": date, "travel_class": "economy"})]
            to = list(dict.fromkeys(to))[:4]
            for cls in (("economy", "business") if len(to) >= 3 else ()):
                items = [{"call": {"name": "get_flight_cost", "arguments": {
                    "travel_from": home, "travel_to": a, "travel_date": date,
                    "travel_class": cls}}, "field": ["travel_cost_list", 0],
                    "label": f"{cls} {home}-{a}", "fresh": "slow", "app": "travel"}
                    for a in to]
                if all(works(i["call"]["name"], i["call"]["arguments"]) for i in items):
                    out.append({"key": f"fare-{cls}", "via": [], "items": items,
                                "ask": f"the {cls} fare on {date} from {home} to each of "
                                       + ", ".join(to)})
            items = [{"call": {"name": "compute_exchange_rate", "arguments": {
                "base_currency": "USD", "target_currency": c, "value": 100}},
                "field": ["exchanged_value"], "label": f"100 USD in {c}", "fresh": "slow",
                "app": "travel"} for c in CURRENCIES]
            if all(works(i["call"]["name"], i["call"]["arguments"]) for i in items):
                out.append({"key": "rates", "via": [], "items": items,
                            "ask": "what 100 USD is in each of " + ", ".join(CURRENCIES)})
        if domain.instances.get("MessageAPI"):
            users = (domain.call("list_users", {}, shadow=True) or {}).get("user_list") or []
            if len(users) >= 3:
                out.append({"key": "users", "ask": "the user id of every user of the "
                            "messaging app", "via": [{"name": "list_users", "arguments": {}}],
                            "items": [{"call": {"name": "get_user_id",
                                                "arguments": {"user": u}},
                                       "field": ["user_id"], "label": f"{u} id",
                                       "fresh": "slow", "app": "message"} for u in users]})
        if domain.instances.get("TradingBot"):
            history = domain.call("get_order_history", {}, shadow=True)
            # An unauthenticated TradingBot returns a list of errors.
            order_ids = history.get("history") if isinstance(history, dict) else None
            orders = [o for o in order_ids or [] if isinstance(o, int)]
            if len(orders) >= 2:
                via = [{"name": "get_order_history", "arguments": {}}]
                for field in ("price", "num_shares"):
                    out.append({"key": f"orders-{field}", "via": via,
                                "ask": f"the {field.replace('_', ' ')} of every order in my "
                                       "trading account",
                                "items": [{"call": {"name": "get_order_details",
                                                    "arguments": {"order_id": o}},
                                           "field": [field], "label": f"order {o} {field}",
                                           "fresh": "slow", "app": "trading"}
                                          for o in orders]})
    finally:
        domain.close()
    return (out, None) if len(out) >= 2 else ([], None)


def build():
    from data.recon.common import reference
    entries = json.loads((DATA / "bfcl-tasks.json").read_text())
    oracle = json.loads((DATA / "bfcl-oracle.json").read_text())
    manifest = json.loads((DATA / "manifest.json").read_text())["datasets"]["bfcl"]
    tasks, cases = [], []
    for entry in entries:
        base = base_task(entry, oracle[entry["id"]]["ground_truth"])
        errors = len(reference({**base, "events": []})["errors"])  # the original's own
        split = "dev" if entry["id"] in manifest["dev"] else "heldout"
        team, write = groups(base)
        for task in overlays(base, probes(base), write_calls(base), NON_IDEMPOTENT, errors,
                             keyed=KEYED, verify=VERIFY, groups=team, team_write=write):
            tasks.append(task)
            cases.append({"case_id": task["id"], "dataset": "lab", "task_id": task["id"],
                          "scenario": task["family"], "split": split,
                          "source_dataset": "bfcl", "source_task_id": entry["id"],
                          "augmented": False, "augmentation": None})
    return tasks, cases
