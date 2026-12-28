"""The frozen algorithm: ``./run freeze`` records it, the tests check it.

Everything that decides what a method does during a run is listed in FILES:
the host (scheduler, access layer, runner and its prompt), our publication
rules, the related-work and baseline methods, the lab server, and the scheduler
presets. The case sets are frozen with it (``DATA_FILES``): the three sets
(main table, appendix, smoke suite), the original-task pool and its split, and
the rebuilt cases they name. ``configs/freeze.json`` holds the sha256 of each file and of every
scheduler preset as resolved. ``tests/test_freeze.py`` fails when any of them
changes, so a change after the freeze is a decision, written down by running
``./run freeze`` again with a reason, not an accident.

Left out on purpose: the model backends (``exp_core/model.py``; adding a
backend does not change a method), the judge and the tables (results can be
scored again offline), and the case builders (the cases are fixed by their
own files).
"""
import argparse
import datetime
import hashlib
import json

from exp_core.settings import CONFIGS, ROOT

RECORD = CONFIGS / "freeze.json"
FILES = (
    "exp_core/access.py", "exp_core/methods.py", "exp_core/policies.py",
    "exp_core/redaction.py", "exp_core/runner.py", "exp_core/runtime.py",
    "exp_core/scheduler.py", "exp_core/scheduler_policy.py",
    "exp_core/contracts/access.json", "exp_core/contracts/operation.schema.json",
    "exp_core/contracts/scheduler.json",
    "exp_core/lab/world.py",
    "ours/method.py", "ours/publication.py", "ours/selection.py",
    # Added 2026-12-10: the runner imports it at run time, and it decides what
    # the catalog arms disclose (two_stage, two_stage_warm, relevance - the
    # three configs/experiments/exp1-ours-* arms).
    "ours/disclosure.py",
    "ours/scheduler.schema.json", "configs/scheduler-presets.json",
)
FOLDERS = ("related_work",)
DATA_FILES = (
    "data/main-cases.json", "data/appendix-cases.json", "data/smoke-cases.json",
    # Added 2026-12-07/08: the RSI set, the M1-M4 ablation set, their smoke
    # suites, the wording 2 x 2 and the tuner's guard rail.
    "data/rsi-cases.json", "data/rsi-smoke-cases.json",
    "data/ablation-cases.json", "data/ablation-smoke-cases.json",
    "data/wording-cases.json", "data/tune-guard-cases.json",
    # Added 2026-12-09: the balanced main table (one case per store per source
    # task) and its smoke suite.
    "data/main-v2-cases.json", "data/smoke-v2-cases.json",
    # Added 2026-12-10: the 300-case main table the paper reports and its
    # smoke suite. The sets between (v3-v5) were steps on the way and are not
    # frozen; v6 is the one a run has to be able to reproduce.
    "data/main-v6-cases.json", "data/smoke-v6-cases.json",
    "data/manifest.json",
    "data/recon-appworld-tasks.json", "data/recon-appworld-cases.json",
    "data/recon-bfcl-tasks.json", "data/recon-bfcl-cases.json",
    "data/recon-tau2-tasks.json", "data/recon-tau2-cases.json",
    "data/recon-wording-tasks.json",
)


def files():
    paths = [ROOT / name for name in (*FILES, *DATA_FILES)]
    for folder in FOLDERS:
        paths.extend(sorted((ROOT / folder).rglob("*.py")))
    return sorted({path.relative_to(ROOT).as_posix() for path in paths})


def current():
    """``{"files": {path: sha256}, "presets": {name: policy sha256}}`` now."""
    from exp_core.policies import policy_sha256
    from exp_core.scheduler_policy import load_presets, resolve
    digests = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in files()}
    presets = {name: policy_sha256(resolve(name)) for name in sorted(load_presets())}
    return {"files": digests, "presets": presets}


def differences(record=None):
    """``[(kind, name, recorded, now)]`` between the record and the tree."""
    record = record or json.loads(RECORD.read_text(encoding="utf-8"))
    now = current()
    out = []
    for kind in ("files", "presets"):
        for name in sorted(set(record[kind]) | set(now[kind])):
            if record[kind].get(name) != now[kind].get(name):
                out.append((kind, name, record[kind].get(name), now[kind].get(name)))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run freeze", description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="only report differences")
    parser.add_argument("--reason", help="why the frozen algorithm is recorded again")
    args = parser.parse_args(argv)
    if args.check:
        changed = differences()
        for kind, name, before, after in changed:
            print(f"{kind:8}{name}: {str(before)[:12]} -> {str(after)[:12]}")
        print("frozen algorithm unchanged" if not changed else f"{len(changed)} differences")
        return 1 if changed else 0
    if not args.reason:
        parser.error("--reason is required when recording the freeze")
    history = []
    if RECORD.is_file():
        old = json.loads(RECORD.read_text(encoding="utf-8"))
        history = old.get("history", []) + [{k: old[k] for k in ("date", "reason")}]
    record = {"date": datetime.date.today().isoformat(), "reason": args.reason,
              **current(), "history": history}
    RECORD.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"recorded {len(record['files'])} files and {len(record['presets'])} presets "
          f"-> {RECORD.relative_to(ROOT)}")
    return 0
