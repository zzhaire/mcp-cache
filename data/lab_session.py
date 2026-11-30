"""One user, four tasks in a row through one host.

``./run session-build`` writes ``data/lab-session-tasks.json`` and
``data/lab-session-cases.json``.

Every task starts a new conversation and signs in again, as a task on its own
would. The tasks need some of the same things: the tool list and the sign-ins
(all of them), exchange rates and item categories (static), balances (slow,
changed by the user's own writes in between). What the host may keep from one
task to the next is the arm's setting (``exp_core/lab/session.py``).
"""
import json

from data.lab_long import (ACCOUNT, CATEGORY, PRICE, RATE, STOCK, build_task, order, read,
                           transfer, turn)
from data.lab_stress import CRED, login
from exp_core.settings import DATA

START = f"{CRED} Sign in to the bank and the shop."
SIGN_IN = [[login("bank"), login("shop")]]

TASKS = [
    ("budget", [
        turn(START, read(ACCOUNT, "checking", "savings", "travel", "bills"), before=SIGN_IN),
        turn("", read(RATE, "EUR", "GBP") + read(CATEGORY, "sku-desk")),
        turn("Move 100 from checking to bills. Then:", read(ACCOUNT, "checking", "bills"),
             before=[transfer("checking", "bills", 100)]),
    ]),
    ("shopping", [
        turn(START, read(CATEGORY, "sku-desk", "sku-chair", "sku-lamp")
             + read(ACCOUNT, "checking"), before=SIGN_IN),
        turn("", read(PRICE, "sku-chair") + read(STOCK, "sku-chair") + read(RATE, "EUR")),
        turn("Order 1 of sku-chair. Then:", read(STOCK, "sku-chair"),
             before=[order("sku-chair", 1)]),
    ]),
    ("trip", [
        turn(START, read(RATE, "EUR", "GBP", "JPY") + read(ACCOUNT, "travel", "savings"),
             before=SIGN_IN),
        turn("", read(CATEGORY, "sku-lamp") + read(ACCOUNT, "checking")),
        turn("Move 150 from savings to travel. Then:", read(ACCOUNT, "savings", "travel"),
             before=[transfer("savings", "travel", 150)]),
    ]),
    ("summary", [
        turn(START, read(ACCOUNT, "checking", "savings", "travel", "bills"), before=SIGN_IN),
        turn("", read(RATE, "EUR", "GBP", "JPY") + read(CATEGORY, "sku-desk", "sku-chair")),
        turn("One last round.", read(ACCOUNT, "checking", "bills") + read(CATEGORY, "sku-lamp")
             + read(RATE, "EUR")),
    ]),
]


# Someone else pays into the user's accounts while no task is running: each
# deposit lands before the first turn of the next task. A balance carried over
# from the task before is then no longer what the server holds.
BETWEEN = [
    {"at_turn": 3, "kind": "deposit", "account": "checking", "amount": 300},
    {"at_turn": 6, "kind": "deposit", "account": "savings", "amount": 50},
    {"at_turn": 6, "kind": "deposit", "account": "travel", "amount": 25},
    {"at_turn": 9, "kind": "deposit", "account": "bills", "amount": 40},
    {"at_turn": 9, "kind": "deposit", "account": "checking", "amount": 10},
]


def build():
    turns = [t for _, task in TASKS for t in task]
    settings = dict(agents=[name for name, task in TASKS for _ in task],
                    tasks=[index for index, (_, task) in enumerate(TASKS) for _ in task])
    return [build_task(
        "lab-session-changed", "session",
        "和 lab-session-tasks 相同的四个任务，但两个任务之间别人往账户里存了钱。"
        "上一个任务里读到的余额到下一个任务时已经不是服务器上的值。",
        turns, events=BETWEEN, **settings), build_task(
        "lab-session-tasks", "session",
        "同一个用户连续做四个任务（预算、购物、出行、汇总），每个任务是一段新对话并重新登录。"
        "任务之间需要一部分相同的东西：工具清单、登录、汇率和商品类别、余额。",
        turns,
        agents=[name for name, task in TASKS for _ in task],
        tasks=[index for index, (_, task) in enumerate(TASKS) for _ in task])]


def main(argv=None):
    tasks = build()
    (DATA / "lab-session-tasks.json").write_text(
        json.dumps(tasks, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cases = [{"case_id": t["id"], "dataset": "lab", "task_id": t["id"], "scenario": t["family"],
              "split": "dev", "augmented": False, "augmentation": None} for t in tasks]
    (DATA / "lab-session-cases.json").write_text(json.dumps({
        "version": "lab-session-cases-v0", "suite": "lab",
        "note": "同一用户的连续任务。由 data/lab_session.py 生成。",
        "cases": cases}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for task in tasks:
        print(f"{task['id']}: {len(task['turns'])} turns, "
              f"{len(task['overlay']['probes'])} asked values, tasks {task['tasks']}")
    return 0
