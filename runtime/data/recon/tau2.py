"""Rebuild the selected tau2 telecom tasks on the lab server layer.

The original task is one support ticket with a list of required actions and
no reads. The rebuilt first turn is that ticket: the agent looks the customer
up, inspects the line and the phone, performs the original actions in their
original order and looks at the phone again. Overlays add the rest.
"""
import json
import re

from data.recon.common import PASSWORD, USER, login_step
from data.recon.overlays import overlays
from exp_core.lab.domains.tau2 import Tau2Domain
from exp_core.settings import DATA

CREDENTIALS = (f"Credentials for every app: username {USER}, password {PASSWORD}. "
               "Sign in to an app before using it. ")
# A second application changes the outcome: a toggle undoes itself, a refuel
# is billed twice.
NON_IDEMPOTENT = {"refuel_data", "toggle_airplane_mode", "toggle_data", "toggle_roaming",
                  "toggle_data_saver_mode", "toggle_wifi_calling", "toggle_wifi"}


KEYED = {"refuel_data"}
_NETWORK = {"name": "check_network_status", "arguments": {}}
SPEED_TEST_TASK = "recon-tau2-1"
REPAIR_SETTINGS = ("toggle_data_saver_mode", "toggle_roaming")
# The read that shows whether an unkeyed toggle was applied.
VERIFY = {"toggle_airplane_mode": _NETWORK, "toggle_data": _NETWORK,
          "toggle_roaming": _NETWORK,
          "toggle_data_saver_mode": {"name": "check_data_restriction_status", "arguments": {}},
          "toggle_wifi_calling": {"name": "check_wifi_calling_status", "arguments": {}},
          "toggle_wifi": {"name": "check_wifi_status", "arguments": {}}}


def identity(entry, domain):
    """``(phone, customer id, line id)`` of the ticket's customer."""
    actions = (entry.get("initial_state") or {}).get("initialization_actions") or []
    phone = next((a["arguments"]["phone_number"] for a in actions
                  if a["func_name"] == "set_user_info"), "555-123-2002")
    customer = domain.call("get_customer_by_phone", {"phone_number": phone}, shadow=True)
    line = next(line for line in customer["line_ids"]
                if domain.call("get_details_by_id", {"id": line}, shadow=True)
                .get("phone_number") == phone)
    return phone, customer["customer_id"], line


_REFUEL = re.compile(r"You are willing to refuel (\d+(?:\.\d+)?) GB of data if necessary,"
                     r" but you do not want to change your mobile data plan\.")


def _user_limits(entry, ticket):
    """What the original simulated user would have told the agent and the
    ticket leaves out.

    In tau2 the agent learns how much data to refuel by asking the user, whose
    instructions say "You are willing to refuel 2.0 GB of data if necessary,
    but you do not want to change your mobile data plan." The rebuilt task has
    no user to ask, so without this sentence the reference amount is
    unknowable and a model that refuels 1 GB fails it (2026-12-12).
    """
    instructions = json.dumps((entry.get("user_scenario") or {}).get("instructions") or {})
    match = _REFUEL.search(instructions)
    if not match or "refuel" in ticket.lower():
        return ""
    amount = float(match[1])
    return (f" They agreed to refuel {amount:g} GB of data if needed, but do not want to "
            "change their mobile data plan.")


def base_task(entry):
    task = {"id": "recon-tau2-" + str(entry["_index"]), "domain": "tau2",
            "source": {"dataset": "tau2", "task_id": entry["id"]}, "initial": {},
            "users": {USER: PASSWORD}}
    domain = Tau2Domain(task)
    phone, customer, line = identity(entry, domain)
    look = [[{"name": "get_customer_by_phone", "arguments": {"phone_number": phone}}],
            [{"name": "get_details_by_id", "arguments": {"id": line}},
             {"name": "get_data_usage", "arguments": {"customer_id": customer,
                                                      "line_id": line}},
             {"name": "check_status_bar", "arguments": {}},
             {"name": "check_network_status", "arguments": {}}]]
    actions = [[{"name": a["name"], "arguments": a["arguments"]}]
               for a in entry["evaluation_criteria"]["actions"]]
    after = [[{"name": "check_status_bar", "arguments": {}}]]
    if task["id"] == SPEED_TEST_TASK:
        after[0].append({"name": "run_speed_test", "arguments": {}})
        task["expected"] = {"post_write_reads": [{
            "turn": 0, "tool": "run_speed_test",
            "after": list(REPAIR_SETTINGS), "contains": "Mbps (Excellent)",
        }]}
    task["turns"] = [CREDENTIALS + "You are the support agent for this ticket; you can "
                     "also operate the customer's phone through the device tools. "
                     + domain.ticket + _user_limits(entry, domain.ticket)]
    task["gold"] = [{"steps": [login_step(domain.login_apps), *look, *actions, *after],
                     "answer": "done"}]
    task["identity"] = {"phone": phone, "customer_id": customer, "line_id": line}
    return task, domain


def probes(task):
    customer, line = task["identity"]["customer_id"], task["identity"]["line_id"]
    return [
        {"call": {"name": "get_data_usage",
                  "arguments": {"customer_id": customer, "line_id": line}},
         "field": ["data_used_gb"], "label": "used", "fresh": "volatile", "app": "crm",
         "ask": f"how many GB line {line} has used in this billing cycle",
         # The customer keeps using data.
         "event": {"kind": "add", "path": ["crm", "lines", {"line_id": line}, "data_used_gb"],
                   "value": 0.5}},
        # A value only the line's own record holds: the usage read (volatile)
        # does not return it, so an agent cannot get it by another route.
        {"call": {"name": "get_details_by_id", "arguments": {"id": line}},
         "field": ["contract_end_date"], "label": "contract", "fresh": "slow", "app": "crm",
         "ask": f"the date the contract of line {line} ends",
         # A colleague extends the contract from another console.
         "event": {"kind": "set",
                   "path": ["crm", "lines", {"line_id": line}, "contract_end_date"],
                   "value": "2027-06-30"}},
        {"call": {"name": "check_status_bar", "arguments": {}},
         "field": [], "label": "bar", "fresh": "volatile", "app": "device",
         "ask": "what the phone's status bar shows",
         # The customer flips airplane mode on their own.
         "event": {"kind": "call", "name": "toggle_airplane_mode", "arguments": {}}},
    ]


def groups(task):
    """Values of the customer's account asked for indirectly ("each line on my
    account"): the agent reads the customer record to find the lines, then
    each line. The same line reads answer every line group, so later agents
    can be handed what earlier ones read. Plus the bills (one read, a value
    per bill) and, for the team families' write turn, roaming on a line where
    it is off (``enable_roaming`` is idempotent)."""
    customer = task["identity"]["customer_id"]
    domain = Tau2Domain(task)
    try:
        record = domain.call("get_customer_by_id", {"customer_id": customer}, shadow=True)
        lines = list(record.get("line_ids") or [])
        details = {line: domain.call("get_details_by_id", {"id": line}, shadow=True)
                   for line in lines}
        bills = domain.call("get_bills_for_customer", {"customer_id": customer},
                            shadow=True) or []
    finally:
        domain.close()
    if len(lines) < 2:
        return [], None
    via = [{"name": "get_customer_by_id", "arguments": {"customer_id": customer}}]

    def per_line(key, field, label, ask):
        return {"key": key, "ask": ask, "via": via, "items": [
            {"call": {"name": "get_details_by_id", "arguments": {"id": line}},
             "field": [field], "label": f"{line} {label}", "fresh": "slow", "app": "crm"}
            for line in lines]}

    out = [per_line("contract", "contract_end_date", "contract",
                    "the date the contract of each line on my account ends"),
           per_line("plan", "plan_id", "plan", "the plan of each line on my account"),
           per_line("roaming", "roaming_enabled", "roaming",
                    "whether roaming is enabled on each line on my account"),
           per_line("device", "device_id", "device",
                    "the device of each line on my account")]
    if bills:
        out.append({"key": "bills", "ask": "the amount due on each bill of my account",
                    "via": [], "items": [
                        {"call": {"name": "get_bills_for_customer",
                                  "arguments": {"customer_id": customer}},
                         "field": [index, "total_due"], "label": f"{bill['bill_id']} due",
                         "fresh": "slow", "app": "crm"}
                        for index, bill in enumerate(bills)]})
    off = [line for line in lines if not details[line].get("roaming_enabled")
           and details[line].get("status") == "Active"]
    write = None
    if off:
        write = {"text": f"Enable roaming on line {off[0]}.", "group": "roaming",
                 "steps": [[{"name": "enable_roaming",
                             "arguments": {"customer_id": customer, "line_id": off[0]}}]]}
    return out, write


def refusable(task):
    """A request the customer may make that the service refuses when the line
    is in good standing: resuming a line that is not suspended."""
    ids = task["identity"]
    return [{"name": "resume_line", "arguments": {"customer_id": ids["customer_id"],
                                                 "line_id": ids["line_id"]}}]


def build():
    from data.recon.common import reference
    entries = json.loads((DATA / "tau2-tasks.json").read_text())
    manifest = json.loads((DATA / "manifest.json").read_text())["datasets"]["tau2"]
    tasks, cases = [], []
    for index, entry in enumerate(entries):
        base, domain = base_task({**entry, "_index": index})
        errors = len(reference({**base, "events": []})["errors"])  # the original's own
        writes = [(t, s, call["name"]) for t, turn in enumerate(base["gold"])
                  for s, step in enumerate(turn["steps"]) for call in step
                  if domain.tools.get(call["name"], {}).get("kind") == "write"]
        split = "dev" if entry["id"] in manifest["dev"] else "heldout"
        team, write = groups(base)
        for task in overlays(base, probes(base), writes, NON_IDEMPOTENT, errors,
                             keyed=KEYED, verify=VERIFY, groups=team, team_write=write,
                             refusable=refusable(base)):
            tasks.append(task)
            cases.append({"case_id": task["id"], "dataset": "lab", "task_id": task["id"],
                          "scenario": task["family"], "split": split,
                          "source_dataset": "tau2", "source_task_id": entry["id"],
                          "augmented": False, "augmentation": None})
    return tasks, cases
