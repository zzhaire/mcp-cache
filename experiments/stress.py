"""Deterministically rebuild the 84 read-only stress workloads, including the shared center."""

import copy
import random

from data.lab_long import ACCOUNT, CATEGORY, RATE, read, turn
from data.lab_stress import BASE, login
from data.lab_team import build_task
from exp_core.lab.domains import make_world
from exp_core.lab.world import TOOLS

pools = {
    "fx": [
        "EUR",
        "GBP",
        "JPY",
        "CAD",
        "AUD",
        "NZD",
        "CHF",
        "SEK",
        "NOK",
        "CNY",
        "HKD",
        "SGD",
        "INR",
        "BRL",
        "MXN",
        "PLN",
        "DKK",
        "THB",
        "IDR",
        "KRW",
        "CZK",
        "ZAR",
        "AED",
        "SAR",
        "TRY",
    ],
    "bank": [
        "checking",
        "savings",
        "travel",
        "bills",
        "groceries",
        "tuition",
        "home",
        "taxes",
        "rentfund",
        "medical",
        "leisure",
        "gifts",
        "rainyday",
        "books",
        "holiday",
        "transit",
        "emergency",
        "pension",
        "dentist",
        "food",
        "utilities",
        "car",
        "school",
        "repairs",
        "family",
    ],
    "shop": [
        "lamp",
        "mug",
        "shelf",
        "book",
        "shelfpin",
        "brush",
        "desk",
        "chair",
        "notebook",
        "ruler",
        "marker",
        "paper",
        "box",
        "toy",
        "mat",
        "cable",
        "pin",
        "clock",
        "rug",
        "folder",
        "plate",
        "spoon",
        "glass",
        "fork",
        "bowl",
    ],
}


def generate():
    initial_states = {}
    for domain, names in pools.items():
        rng = random.Random(20261224 + list(pools).index(domain))
        assert len(set(names)) == 25
        names = names.copy()
        rng.shuffle(names)
        initial = copy.deepcopy(BASE)
        initial["bank"]["accounts"] = {}
        initial["shop"]["items"] = {}
        initial["ref"]["rates"] = {}
        if domain == "fx":
            initial["ref"]["rates"] = {
                k: v / 1000 for k, v in zip(names, rng.sample(range(231, 1980), 25))
            }
        if domain == "bank":
            initial["bank"]["accounts"] = {
                k: {"owner": "alice", "balance": v}
                for k, v in zip(names, rng.sample(range(120, 980), 25))
            }
        if domain == "shop":
            names = ["sku-" + v for v in names]
            initial["shop"]["items"] = {
                k: {"name": k[4:].title(), "category": v, "price": 20, "stock": 7}
                for k, v in zip(
                    names,
                    rng.sample(
                        [
                            "office",
                            "home",
                            "travel",
                            "garden",
                            "outdoor",
                            "study",
                            "storage",
                            "personal",
                            "kitchen",
                            "dining",
                            "games",
                            "crafts",
                            "art",
                            "audio",
                            "media",
                            "bath",
                            "hobby",
                            "repair",
                            "lighting",
                            "cleaning",
                            "sports",
                            "devices",
                            "bedroom",
                            "pets",
                            "tools",
                        ],
                        25,
                    ),
                )
            }
        initial_states[domain] = initial
    levels = {
        "tools": [20, 30, 40, 60, 80, 120, 160, 200, 240, 320],
        "density": [0, 8, 20, 28, 40, 48, 56, 60, 72, 80],
        "turns": list(range(3, 13)),
    }
    tasks = {}
    profiles = []
    for domain in ["bank", "shop", "fx"]:
        base = initial_states[domain]
        for factor, vals in levels.items():
            for level in vals:
                options = dict(tools=80, density=40, turns=5)
                options[factor] = level
                tools, density, turns = options.values()
                t = f"pressure-{domain}-c{tools}-d{density}-t{turns}"
                profiles.append(
                    dict(
                        task_id=t,
                        domain=domain,
                        factor=factor,
                        level=level,
                        **options,
                        full=factor == "density",
                    )
                )
                if t in tasks:
                    continue
                initial = copy.deepcopy(base)
                values = {
                    "fx": initial["ref"]["rates"],
                    "bank": initial["bank"]["accounts"],
                    "shop": initial["shop"]["items"],
                }[domain]
                if turns >= 8:
                    if domain == "fx":
                        values.update(
                            {
                                k: round(2.11 + j * 0.073, 3)
                                for j, k in enumerate(
                                    [
                                        "ILS",
                                        "BGN",
                                        "PHP",
                                        "HUF",
                                        "MYR",
                                        "RON",
                                        "EGP",
                                        "CLP",
                                        "COP",
                                        "PEN",
                                        "QAR",
                                    ]
                                )
                            }
                        )
                    if domain == "bank":
                        values.update(
                            {
                                k: {"owner": "alice", "balance": 1130 + 7 * j}
                                for j, k in enumerate(
                                    [
                                        "mortgage",
                                        "water",
                                        "camera",
                                        "power",
                                        "parking",
                                        "dental",
                                        "insurance",
                                        "studio",
                                        "fitness",
                                        "charity",
                                        "college",
                                    ]
                                )
                            }
                        )
                    if domain == "shop":
                        values.update(
                            {
                                "sku-" + k: {
                                    "name": k.title(),
                                    "category": v,
                                    "price": 20,
                                    "stock": 7,
                                }
                                for k, v in zip(
                                    [
                                        "tape",
                                        "backpack",
                                        "compass",
                                        "hat",
                                        "jar",
                                        "keyboard",
                                        "glove",
                                        "basket",
                                        "saw",
                                        "kettle",
                                        "chalk",
                                    ],
                                    [
                                        "packing",
                                        "bags",
                                        "navigation",
                                        "apparel",
                                        "containers",
                                        "computers",
                                        "safety",
                                        "laundry",
                                        "hardware",
                                        "appliances",
                                        "education",
                                    ],
                                )
                            }
                        )
                names = list(values)
                need = turns * 5 * density // 100
                choices = []
                plan = []
                next_new = 0
                seen = set()
                reused = 0
                for i in range(turns):
                    repeat = (
                        0
                        if not i
                        else (i * need // (turns - 1) - (i - 1) * need // (turns - 1))
                    )
                    picked = (choices[-1][:repeat] if i else []) + names[
                        next_new : next_new + 5 - repeat
                    ]
                    assert len(set(picked)) == 5
                    next_new += 5 - repeat
                    reused += len(set(picked) & seen)
                    seen.update(picked)
                    random.Random(520 + i).shuffle(picked)
                    choices.append(picked)
                    kind = {"bank": ACCOUNT, "shop": CATEGORY, "fx": RATE}[domain]
                    lead = (
                        "For this report:"
                        if domain == "fx"
                        else f"The {domain} username is alice, password pw-alice. Sign in if needed."
                    )
                    before = [[login(domain)]] if domain != "fx" and not i else []
                    plan.append(turn(lead, read(kind, *picked), before=before))
                assert reused * 100 == density * turns * 5
                task = build_task(
                    t,
                    "pressure",
                    "Controlled read-only handoff",
                    plan,
                    initial,
                    agents=[f"agent-{i}" for i in range(turns)],
                    catalog_padding=tools - len(TOOLS),
                    catalog_ttl_ms=600000,
                )
                assert len(make_world(task).tools) == tools
                tasks[t] = task
    assert len(tasks) == 84 and len(profiles) == 90
    return list(tasks.values())
