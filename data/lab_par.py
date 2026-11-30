"""Agents that work at the same time through one host.

``./run par-build`` writes ``data/lab-par-tasks.json`` and
``data/lab-par-cases.json``.

In ``lab_long`` and ``lab_gain`` agents take turns: when one starts, the other
has finished and everything it read is in the host's cache. Here a lead agent
hands three agents their questions at once (``"parallel"``): in a round each
decides on what the host knew when the round began.

- ``lab-par-overlap``: four rounds of three agents whose questions overlap.
  In the first and the last round they need values nobody has read yet.
- ``lab-par-overlap-seq``: the same turns, one after another. The difference
  to the case above is what working at the same time costs.
- ``lab-par-control``: same shape, nothing shared - every agent asks for
  volatile values of its own.

Within a round no agent writes: the lead agent's writes sit between rounds, so
what a question should be answered with does not depend on who was first.
"""
import json

from data.lab_long import (ACCOUNT, CATEGORY, PRICE, RATE, SHARED, STOCK, build_task, order,
                           read, transfer, turn)
from data.lab_stress import CRED, login
from exp_core.settings import DATA

L, F, S, R = "lead", "finance", "shopping", "reporting"
FIRST = f"{CRED} {SHARED}"


def rounds(first, second, third, fourth):
    """Lead signs in, then four rounds of (finance, shopping, reporting) with a
    write by the lead between them."""
    return [
        (L, turn(f"{CRED} Sign in to the bank and the shop.", read(ACCOUNT, "checking"),
                 before=[[login("bank"), login("shop")]])),
        *[(agent, turn(FIRST, probes)) for agent, probes in zip((F, S, R), first)],
        *[(agent, turn("", probes)) for agent, probes in zip((F, S, R), second)],
        (L, turn("Move 200 from savings to checking. Then:", read(ACCOUNT, "savings", "checking"),
                 before=[transfer("savings", "checking", 200)])),
        *[(agent, turn("", probes)) for agent, probes in zip((F, S, R), third)],
        (L, turn("Order 1 of sku-pen. Then:", read(STOCK, "sku-pen"),
                 before=[order("sku-pen", 1)])),
        *[(agent, turn("One last round.", probes)) for agent, probes in zip((F, S, R), fourth)],
    ]


GROUPS = [[1, 2, 3], [4, 5, 6], [8, 9, 10], [12, 13, 14]]

OVERLAP = rounds(
    # Cold: nobody has read these, and all three need some of the same.
    (read(ACCOUNT, "checking", "savings", "travel") + read(RATE, "EUR"),
     read(CATEGORY, "sku-desk", "sku-chair", "sku-lamp") + read(RATE, "EUR")
     + read(ACCOUNT, "checking"),
     read(ACCOUNT, "checking", "savings") + read(RATE, "EUR") + read(CATEGORY, "sku-desk")),
    # Warm: each needs what another one read in the round before.
    (read(ACCOUNT, "savings", "travel") + read(CATEGORY, "sku-desk"),
     read(ACCOUNT, "checking", "savings") + read(CATEGORY, "sku-chair") + read(PRICE, "sku-desk"),
     read(ACCOUNT, "checking", "travel") + read(RATE, "EUR")
     + read(CATEGORY, "sku-lamp", "sku-chair")),
    # After the lead's transfer, which it followed by reading both balances.
    (read(ACCOUNT, "checking", "savings", "travel"),
     read(ACCOUNT, "checking") + read(CATEGORY, "sku-desk") + read(RATE, "EUR")
     + read(STOCK, "sku-chair"),
     read(ACCOUNT, "checking", "savings", "travel") + read(RATE, "EUR")),
    # Partly cold again: bills and two rates are new to everyone.
    (read(RATE, "GBP", "JPY") + read(ACCOUNT, "bills", "checking"),
     read(ACCOUNT, "bills", "checking") + read(CATEGORY, "sku-chair") + read(RATE, "GBP"),
     read(ACCOUNT, "checking", "savings", "travel", "bills") + read(CATEGORY, "sku-desk")),
)

CONTROL = rounds(
    *[(read(PRICE, "sku-lamp") + read(STOCK, "sku-lamp"),
       read(PRICE, "sku-chair") + read(STOCK, "sku-chair"),
       read(PRICE, "sku-desk") + read(STOCK, "sku-desk"))] * 4)


def build():
    def task(task_id, family, note, plan, **extra):
        return build_task(task_id, family, note, [t for _, t in plan],
                          agents=[agent for agent, _ in plan], **extra)
    return [
        task("lab-par-overlap", "par_overlap",
             "一个牵头智能体加三个同时工作的智能体，共四轮。三者问的东西有重叠；"
             "第一轮和最后一轮里有谁都没读过的值。", OVERLAP, parallel=GROUPS),
        task("lab-par-overlap-seq", "par_overlap_seq",
             "与 lab-par-overlap 完全相同的提问，但智能体一个接一个地工作。", OVERLAP),
        task("lab-par-control", "par_control",
             "对照：形状相同，但每个智能体只问自己的易变值，没有可共享的内容。",
             CONTROL, parallel=GROUPS),
    ]


def main(argv=None):
    tasks = build()
    (DATA / "lab-par-tasks.json").write_text(
        json.dumps(tasks, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cases = [{"case_id": t["id"], "dataset": "lab", "task_id": t["id"], "scenario": t["family"],
              "split": "dev", "augmented": False, "augmentation": None} for t in tasks]
    (DATA / "lab-par-cases.json").write_text(json.dumps({
        "version": "lab-par-cases-v0", "suite": "lab",
        "note": "同时工作的多智能体：重叠、同样提问的顺序版、无可共享内容的对照。"
                "由 data/lab_par.py 生成。",
        "cases": cases}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for task in tasks:
        print(f"{task['id']}: {len(task['turns'])} turns, "
              f"{len(task['overlay']['probes'])} asked values, "
              f"{len(task['expected']['write_log'])} writes, parallel {task.get('parallel')}")
    return 0
