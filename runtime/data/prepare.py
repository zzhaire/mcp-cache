"""The original tasks of each public dataset: ``./run prepare`` writes
``data/{bfcl,appworld,tau2}-tasks.json`` (and ``bfcl-oracle.json``) and the
dev/heldout split in ``data/manifest.json``.

Every pool is ordered by ``sha256("20261116:" + id)``, without looking at any
score. The first 20 tasks of each dataset were chosen on 2026-11-16, the first
10 of them are the dev split and the rest heldout. On 2026-12-04 each pool was
extended along the same order (docs/main-set-draft.md, R1): the first 20 are
unchanged and every added task is heldout, so the dev split and everything
tuned on it stay as they were.

- BFCL (multi_turn_base): tasks whose involved classes the lab server supports
  (TwitterAPI is not); 60 tasks.
- AppWorld: one task per generator; train generators first, as in 2026-11,
  then the dev generators not already used; 49 tasks.
- tau2-bench telecom: the ``base`` split; 60 tasks.

Fields of the manifest not written here (status notes, executor version) are
kept as they are.
"""
import hashlib
import json

import bfcl_eval
from pathlib import Path

from exp_core.settings import APPWORLD_ROOT, DATA, TAU2_ROOT

SEED = 20261116
FIRST = 20        # chosen on 2026-11-16
DEV = 10          # the first DEV of FIRST are the dev split
SIZE = {"bfcl": 60, "tau2": 60}
REV = "60e37c7a19672769a6034c45a5c8b36e7cd3768b"


def ordered_key(value):
    return hashlib.sha256(f"{SEED}:{value}".encode()).hexdigest()


def ordered(values, key=lambda x: x):
    return sorted(values, key=lambda x: ordered_key(key(x)))


def write(name, value):
    (DATA / name).write_text(json.dumps(value, indent=2))


def bfcl():
    from exp_core.lab.domains.bfcl import APPS
    supported = set(APPS) | {"MathAPI"}
    base = Path(bfcl_eval.__file__).parent / "data"
    entries = [json.loads(x) for x in
               (base / "BFCL_v4_multi_turn_base.json").read_text().splitlines()]
    answers = {x["id"]: x for x in map(json.loads, (
        base / "possible_answer" / "BFCL_v4_multi_turn_base.json").read_text().splitlines())}
    chosen = ordered([x for x in entries if set(x["involved_classes"]) <= supported],
                     key=lambda x: x["id"])[:SIZE["bfcl"]]
    write("bfcl-oracle.json", {x["id"]: answers[x["id"]] for x in chosen})
    return chosen, [x["id"] for x in chosen]


def appworld():
    root = APPWORLD_ROOT / "data"

    def per_generator(split):
        groups = {}
        for task in ordered((root / f"datasets/{split}.txt").read_text().split()):
            groups.setdefault(task.split("_")[0], task)
        return ordered(groups.values())

    train = per_generator("train")
    used = {t.split("_")[0] for t in train}
    ids = train + [t for t in per_generator("dev") if t.split("_")[0] not in used]
    return [{"id": x, "spec": json.loads((root / "tasks" / x / "specs.json").read_text())}
            for x in ids], ids


def tau2():
    # tau2-bench v1.0.1 as installed (the same tasks as the pinned revision REV).
    domain = Path(TAU2_ROOT) / "data/tau2/domains/telecom"
    base = set(json.loads((domain / "split_tasks.json").read_text())["base"])
    entries = json.loads((domain / "tasks.json").read_text())
    chosen = ordered([x for x in entries if x["id"] in base], key=lambda x: x["id"])[:SIZE["tau2"]]
    return chosen, [x["id"] for x in chosen]


def main(argv=None):
    path = DATA / "manifest.json"
    manifest = json.loads(path.read_text())
    for dataset, build in (("bfcl", bfcl), ("appworld", appworld), ("tau2", tau2)):
        tasks, ids = build()
        entry = manifest["datasets"][dataset]
        before = entry["dev"] + entry["heldout"]
        if ids[:FIRST] != before[:FIRST]:
            raise ValueError(f"{dataset}: the first {FIRST} tasks are not the ones of 2026-11-16")
        write(f"{dataset}-tasks.json", tasks)
        entry["dev"], entry["heldout"] = ids[:DEV], ids[DEV:]
        entry["task_file_sha256"] = hashlib.sha256(
            (DATA / f"{dataset}-tasks.json").read_bytes()).hexdigest()
        print(f"{dataset}: {len(ids)} tasks, {DEV} dev, {len(ids) - DEV} heldout")
    manifest["selection"] = ("sha256(seed:id), without performance filtering; "
                             "extended along the same order on 2026-12-04")
    write("manifest.json", manifest)
    return 0


if __name__ == "__main__":
    main()
