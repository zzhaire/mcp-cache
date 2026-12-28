"""Build one hash-verified experiment in a private, short-lived directory."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOCK = json.loads((HERE / "lock.json").read_text())
BASELINES = ("B0", "B0-P", "B1", "B3", "B4", "B5-Hierarchical", "Full Static Cache")
MAIN = (*BASELINES, "Ours")
ABLATION = (
    "B0",
    "Ours",
    "FullCatalog",
    "NoStateB0",
    "DiscloseOnly",
    "NoWriteInvalidation",
)
PAIRS = ("Full Static Cache", "Ours")


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def check(condition, message):
    if not condition:
        raise ValueError(message)


def variant(suite, arm):
    if arm in BASELINES:
        return "baseline"
    if suite == "ablation":
        return {
            "NoStateB0": "no_disclosure",
            "NoWriteInvalidation": "no_invalidation",
        }.get(arm, "ablation")
    return "main"


def prepare(directory, version, data=None):
    """Patches never touch the checkout. Import only one runtime per process."""
    root = Path(directory).resolve()
    lab = root / "runtime"
    shutil.copytree(
        ROOT / "runtime",
        lab,
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.local.json",
            "*.env",
            "recon-*.json",
            "bfcl-*.json",
            "tau2-tasks.json",
            "appworld-tasks.json",
        ),
    )
    for patch in {
        "main": (),
        "baseline": ("baseline",),
        "ablation": ("ablation",),
        "no_disclosure": ("ablation", "no_disclosure"),
        "no_invalidation": ("ablation", "no_invalidation"),
    }[version]:
        subprocess.run(
            [
                "git",
                "apply",
                "--no-index",
                "--whitespace=nowarn",
                str(HERE / "patches" / (patch + ".patch")),
            ],
            cwd=lab,
            check=True,
        )
    if data is not None:
        # The telecom worker loads its native pool on the first tool call.
        check(
            (data / "tau2-tasks.json").is_file(), "Missing tau2-tasks.json. See docs/rerun.md"
        )
        shutil.copyfile(data / "tau2-tasks.json", lab / "data/tau2-tasks.json")
        for source in ("appworld", "tau2", "bfcl"):
            name = f"recon-{source}-tasks.json"
            check((data / name).is_file(), f"Missing {name}. See docs/rerun.md")
            shutil.copyfile(data / name, lab / "data" / name)
    vectors = ROOT / "vectors.npz"
    check(digest(vectors) == LOCK["vectors"], "Vector checksum mismatch")
    shutil.copyfile(vectors, root / "vectors.npz")
    sys.path.insert(0, str(lab))
    os.chdir(lab)
    from exp_core import runner

    check(runner.ROOT == lab, "Unexpected import path")
    check(runner.code_sha256() == LOCK["code"][version], f"Code drift in {version}")
    return runner


def policy(runner, arm):
    from rc_policy import arm_for

    method, config = arm_for(arm if arm in BASELINES else "Ours")
    if arm == "FullCatalog":
        config["e2_catalog"] = arm
    elif arm == "NoStateB0":
        config["scheduler"]["overrides"]["publish"].update(
            read_results=False, operations=False
        )
    elif arm == "DiscloseOnly":
        config["scheduler"]["overrides"]["publish"]["serve_hits"] = False
    resolved = runner.resolve_policy(method, config)
    check(runner.policy_sha256(resolved) == LOCK["policy"][arm], f"Policy drift for {arm}")
    return method, config


def tasks(suite):
    from exp_core.matrix import load_task_table, suite_sha256_for, task_sha256

    raw = (HERE / f"{suite}.json").read_bytes()
    cases = json.loads(raw)["cases"]
    if suite == "stress":
        from stress import generate

        Path("data/recon-stress-tasks.json").write_text(json.dumps(generate()))
    table = load_task_table(datasets={"lab"})
    expected = LOCK["suites"][suite]
    hashes = {c["task_id"]: task_sha256(table["lab"][c["task_id"]]) for c in cases}
    mismatch = [t for t, h in expected["tasks"].items() if hashes.get(t) != h]
    check(hashes == expected["tasks"], f"Task drift: {mismatch[:5]}. See docs/rerun.md")
    check(suite_sha256_for(raw, cases, table=table) == expected["sha256"], "Suite drift")
    return cases
