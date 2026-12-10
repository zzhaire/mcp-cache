"""Wording variants of the external-change cases: ask anew without saying so,
and say so with nothing changed.

In the rebuilt benchmarks the turn in which a value is changed from outside
always asks "Check again and tell me the current values: ...", and the turns
in which nothing changed never do. A host rule that re-reads only when the
user asks to check again is then never wrong on them. This module splits the
two apart, as a 2 x 2 with the existing families:

- ``<family>_quiet``: the same external change, but the follow-up asks the
  way the first question did ("Tell me: ..."). A host that keeps vouching for
  a value the user does not explicitly ask to recheck hands over a stale one.
- ``steady_again``: the external-slow task without its change; the follow-up
  still says "Check again ...". Re-reading here is wasted.

The source tasks are read from the frozen ``data/recon-*-tasks.json`` and are
not changed; the variants go to ``data/recon-wording-tasks.json`` (loaded with
the other rebuilt tasks) and ``data/wording-cases.json``, keeping each source
task's split.

usage: python -m data.recon.wording
"""
import copy
import json

from data.recon.common import finish
from data.recon.overlays import _checks
from exp_core.settings import DATA

DATASETS = ("bfcl", "tau2", "appworld")
AGAIN = "Check again and tell me the current values: "
PLAIN = "Tell me: "


def _follow_up(task):
    """Index of the turn that asks again (the last one), checked to start with AGAIN."""
    index = len(task["turns"]) - 1
    if not task["turns"][index].startswith(AGAIN):
        raise ValueError(f"{task['id']}: last turn does not ask to check again")
    return index


def quiet(task):
    """Same change, asked without saying "again"; the reference answers do not move."""
    out = copy.deepcopy(task)
    index = _follow_up(out)
    out["turns"][index] = PLAIN + out["turns"][index][len(AGAIN):]
    out["id"] = f"{task['id']}-quiet"
    out["family"] = f"{task['family']}_quiet"
    return out


def steady(task):
    """No change, still asked to check again; the expected answers are derived anew."""
    out = copy.deepcopy(task)
    _follow_up(out)
    out["id"] = f"{task['id']}-steady"
    out["family"] = "steady_again"
    out["events"] = []
    probes_by_turn = {}
    for probe in task["overlay"]["probes"]:
        probes_by_turn.setdefault(probe["turn"], []).append(probe)
    # Errors the original task's own reference run meets are part of it (as in
    # overlays._build); the variant must not add any.
    out["reference_errors_ok"] = True
    _, run = finish(out)
    _, before = finish({**copy.deepcopy(task), "reference_errors_ok": True})
    if len(run["errors"]) > len(before["errors"]) or len(run["answers"]) != len(out["turns"]):
        raise ValueError(f"{out['id']}: removing the change breaks the reference run")
    checks = [c for turn, probes in sorted(probes_by_turn.items())
              for c in _checks(run, turn, probes)]
    done, _ = finish(out, checks)
    done.pop("reference_errors_ok")
    done["overlay"] = copy.deepcopy(task["overlay"])
    return done


def build():
    tasks, cases = [], []
    for dataset in DATASETS:
        source = {t["id"]: t for t in json.loads(
            (DATA / f"recon-{dataset}-tasks.json").read_text(encoding="utf-8"))}
        for case in json.loads((DATA / f"recon-{dataset}-cases.json").read_text(
                encoding="utf-8"))["cases"]:
            if case["scenario"] not in ("external_slow", "external_volatile"):
                continue
            task = source[case["task_id"]]
            made = [quiet(task)]
            if case["scenario"] == "external_slow":
                made.append(steady(task))
            for variant in made:
                tasks.append(variant)
                cases.append({**case, "case_id": variant["id"], "task_id": variant["id"],
                              "scenario": variant["family"], "source_case": case["case_id"]})
    (DATA / "recon-wording-tasks.json").write_text(
        json.dumps(tasks, indent=1, ensure_ascii=False), encoding="utf-8")
    (DATA / "wording-cases.json").write_text(json.dumps({
        "version": "wording-v0", "suite": "lab",
        "note": "外部改值族的措辞变体：_quiet = 值被外部改了、追问不说“再查”；"
                "steady_again = 值没变、追问仍说“再查”。源任务取自冻结的 recon-*-tasks.json，"
                "split 沿用源 case。见 data/recon/wording.py。",
        "cases": cases}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    from collections import Counter
    print(len(tasks), "tasks", dict(Counter((c["scenario"], c["split"]) for c in cases)))
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
